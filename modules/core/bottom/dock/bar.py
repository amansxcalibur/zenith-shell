from __future__ import annotations

import cairo
from loguru import logger
from typing import TYPE_CHECKING

from fabric.widgets.box import Box
from fabric.widgets.stack import Stack
from fabric.core.service import Signal

from config import namespaces
from config.config import config
from config.info import IS_WAYLAND

from modules.special import DateTime
from modules.systray import SystemTray
from modules.weather import WeatherMini
from modules.special import ActionButton
from modules.controls import ControlsManager
from modules.calendar_popup import CalendarPopup
from modules.power_profiles import PowerProfilesSelector
from modules.metrics.metrics import MetricsSmall, Battery

from services.animator import Animator

from utils.helpers import keep_window
from utils.cursor import add_hover_cursor
from utils.colors import bind_glass, bind_theme

from widgets.window_shape import shape_window
from widgets.edge_clip_viewport import EdgeClipViewport
from widgets.popup_window.shared_popup_window import SharedPopupWindow

from wm import get_wm

from .auto_hide import AutoHide
from .hole_controller import HoleController
from .surface import EDGE, HOLE_CURVE, HOLE_DURATION, HOLE_FLARE, DockSurface
from .placement import (
    DOCK_PADDING,
    PILL_HOLE_EXTRA,
    PILL_RADIUS,
    DockEdge,
    DockInsets,
    current_placement,
)

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # type: ignore

if IS_WAYLAND:
    from fabric.widgets.wayland import WaylandWindow as Window
else:
    from utils.x11_stacking import stack_below
    from widgets.overrides import PatchedX11Window as Window

if TYPE_CHECKING:
    from ..pill import Pill

# px, concentric with the pill, and with its border ring when it has one
PILL_HOLE_RADIUS = PILL_RADIUS + EDGE + DOCK_PADDING

HORIZONTAL_FORMATS = ["%I:%M %p", "%H:%M", "%A", "%-d %b %Y"]
# stacked to fit the narrow rail; no weekday or month name, they widen the dock
VERTICAL_FORMATS = ["%H\n%M", "%I\n%M\n%p", "%-d\n%m\n%y"]


class DockBar(Window):
    WIN_ROLE = namespaces.DOCK

    @Signal
    def insets_changed(self): ...

    def __init__(self, pill: Pill, **kwargs):
        self.placement = current_placement()
        is_auto_hiding = config.get("bar.AUTO_HIDE")
        self._is_room_reserved = not is_auto_hiding

        if IS_WAYLAND:
            super().__init__(
                # on bottom, every redraw invalidates Hyprland's whole-screen blur cache
                layer="top",
                title=self.WIN_ROLE,
                anchor=self.placement.layer_anchor,
                exclusivity="none" if is_auto_hiding else "auto",
                pass_through=False,
                visible=True,
                all_visible=True,
                **kwargs,
            )
        else:
            super().__init__(
                name="dock-bar",
                layer="bottom",
                title=self.WIN_ROLE,
                geometry=self.placement.edge.value,
                type_hint="notification" if self.placement.vertical else "dock",
                # i3 always reserves room for a dock, and focuses a floating one on hover
                type="popup" if is_auto_hiding else "top-level",
                visible=True,
                all_visible=True,
                h_expand=True,
                v_expand=True,
                **kwargs,
            )
            self.set_role(self.WIN_ROLE)

        self._pill_ref = pill
        pill.dock_bar = self  # lets the pill open/close us directly

        bind_theme(self)
        self.connect("delete-event", lambda *_: keep_window(self))

        self.is_open = False
        self.is_shown = True
        self._pill_is_docked = True
        self._auto_hide: AutoHide | None = None
        self._last_insets: DockInsets | None = None

        self.init_modules()
        self.build_bar()
        if not IS_WAYLAND and (self.placement.vertical or is_auto_hiding):
            self._span_screen_edge()
            if not is_auto_hiding:
                self.connect("configure-event", self._on_side_dock_configured)

        self._last_insets = self.insets
        self.surface.connect("size-allocate", self._on_surface_allocated)

        self.add_keybinding("Escape", lambda *_: self.close())
        self.show_all()

        if is_auto_hiding:
            get_wm().connect_windows_restacked(self.stack_under_pill)
            # in step with the pill's lift
            self._slide_animator = Animator(
                bezier_curve=HOLE_CURVE,
                duration=HOLE_DURATION,
                tick_widget=self,
                notify_value=lambda p, *_: self._on_slide_tick(p.value),
                on_finished=self._on_slide_finished,
            )
            # fabric resets the input region on every allocation
            self.connect("size-allocate", self._sync_input_region)
            self._auto_hide = AutoHide(self, pill)

    def init_modules(self):
        self.controls = ControlsManager()
        vertical = self.placement.vertical

        self.module_map = {
            "workspaces": lambda: get_wm().build_workspaces(vertical=vertical),
            "systray": lambda: SystemTray(vertical=vertical),
            "metrics": lambda: MetricsSmall(vertical=vertical),
            "battery": lambda: Battery(vertical=vertical),
            "weather_mini": lambda: WeatherMini(vertical=vertical),
            "vol_brightness_box": lambda: self.controls.get_controls_box(
                vertical=vertical
            ),
            "date_time": lambda: Box(
                name="date-time-container",
                style_classes="vertical" if vertical else "",
                orientation="v" if vertical else "h",
                v_expand=True,
                children=self._date_time(vertical),
            ),
            "actions": lambda: add_hover_cursor(
                ActionButton(
                    popup_align="end"
                    if self.placement.edge is DockEdge.RIGHT
                    else "start"
                )
            ),
            "power_profiles": PowerProfilesSelector,
        }

        self.modules_start = self._load_modules(config.get("bar.modules.left"))
        self.modules_end = self._load_modules(config.get("bar.modules.right"))[::-1]

    def _date_time(self, vertical: bool) -> DateTime:
        date_time = DateTime(
            name="date-time",
            formatters=VERTICAL_FORMATS if vertical else HORIZONTAL_FORMATS,
        )
        calendar_popup = CalendarPopup()
        popup_win = SharedPopupWindow()

        def _on_enter(*_):
            if not (popup_win.get_visible() and popup_win.pointing_widget is date_time):
                calendar_popup.show_today()

        # before add_child, so this runs ahead of the popup's own hover handler
        date_time.connect("enter-notify-event", _on_enter)
        popup_win.add_child(pointing_widget=date_time, child=calendar_popup)
        return date_time

    def _load_modules(self, names: list[str]) -> list[Box]:
        modules = []
        for name in names:
            if name not in self.module_map:
                logger.warning(
                    f"[Warning] Module '{name}' is not defined in module_map."
                )
                continue
            try:
                widget = self.module_map[name]()
            except Exception as e:
                logger.error(f"[Error] Failed to initialize module '{name}': {e}")
                continue

            module = Box(
                name="dock-module",
                orientation=self.placement.orientation,
                style=self.placement.module_padding_style,
                children=widget,
            )
            # modules lift on hover, so anchor popups to the box or they bob along
            module.is_popup_anchor = True
            modules.append(module)
        return modules

    def build_bar(self):
        self.surface = DockSurface(self.placement)
        bind_glass(self.surface)

        # holes are drawn in the order they're added, so this order matters
        self.holes_start = HoleController(
            self.surface, self.placement, self.modules_start, side="start"
        )
        self.pill_hole = (
            self.surface.add_hole(radius=PILL_HOLE_RADIUS)
            if self.placement.seats_pill
            else None
        )
        self.holes_end = HoleController(
            self.surface, self.placement, self.modules_end, side="end"
        )
        self.start_clip = self._clip_row(self.holes_start, edge="start")
        self.end_clip = self._clip_row(self.holes_end, edge="end")

        if self.placement.seats_pill:
            self.surface.children = [
                self.start_clip,
                self._build_pill_slot(),
                self.end_clip,
            ]
            size_group = Gtk.SizeGroup.new(Gtk.SizeGroupMode.HORIZONTAL)
            size_group.add_widget(self.start_clip)
            size_group.add_widget(self.end_clip)
        else:
            self.pill_dock = None
            self.stack = None
            self.surface.children = [self.start_clip, self.end_clip]

        self.children = self.surface

    def _clip_row(self, holes: HoleController, edge: str) -> EdgeClipViewport:
        clip = EdgeClipViewport(
            holes.widget,
            edge=edge,
            orientation=self.placement.orientation,
            **self.placement.expand_along(),
        )
        holes.set_clip(clip)
        return clip

    def _build_pill_slot(self) -> Stack:
        # invisible spacer the size of the pill, the surface cuts the hole around it.
        # the pads keep the hole's flares off the rows
        self.pill_dock = Box(name="dock-pill-slot")
        pad_style = f"min-width: {HOLE_FLARE + PILL_HOLE_EXTRA}px;"
        self.pill_slot = Box(
            children=[
                Box(name="dock-pill-pad", h_expand=True, style=pad_style),
                self.pill_dock,
                Box(name="dock-pill-pad", h_expand=True, style=pad_style),
            ]
        )
        self.compact = Box(style="min-width:1px; min-height:1px;")
        self.stack = Stack(
            transition_duration=300,
            transition_type="over-up",
            children=[self.pill_slot, self.compact],
        )
        self.stack.set_interpolate_size(True)
        self.stack.set_homogeneous(False)
        return self.stack

    def _span_screen_edge(self):
        # a floating X11 window isn't stretched by the window manager
        geometry = Gdk.Display.get_default().get_primary_monitor().get_geometry()
        if self.placement.vertical:
            self.set_size_request(-1, geometry.height)
        else:
            self.set_size_request(geometry.width, -1)

    def _on_side_dock_configured(self, _window, event) -> bool:
        # i3 widens a floating window to at least 75px when it starts managing
        # it, as it does for every window on restart. It doesn't apply that
        # minimum to a resize the window asks for, so ask for the rail's width.
        if event.width != self.get_preferred_width().natural_width:
            GLib.idle_add(self._restore_side_dock_width)
        return False

    def _restore_side_dock_width(self) -> bool:
        window = self.get_window()
        if window is not None:
            window.resize(self.get_preferred_width().natural_width, window.get_height())
        return False

    @property
    def insets(self) -> DockInsets:
        """Room the dock currently takes from each side of the screen."""
        thickness = self.surface.thickness if self.is_shown else 0
        match self.placement.edge:
            case DockEdge.LEFT:
                return DockInsets(left=thickness)
            case DockEdge.RIGHT:
                return DockInsets(right=thickness)
            case _:
                return DockInsets(bottom=thickness)

    def _check_insets(self) -> None:
        insets = self.insets
        if insets != self._last_insets:
            self._last_insets = insets
            # other windows move in response, so not mid-allocation
            GLib.idle_add(self._emit_insets_changed)

    def _emit_insets_changed(self) -> bool:
        self._apply_reserved_room()
        self.insets_changed()
        return False

    def _apply_reserved_room(self):
        is_taking_room = self.is_shown and self._is_room_reserved
        get_wm().set_dock_width(self.surface.thickness if is_taking_room else 0)

    def set_room_reserved(self, is_reserved: bool):
        self._is_room_reserved = is_reserved
        if IS_WAYLAND:
            self.exclusivity = "auto" if is_reserved else "none"
        self._apply_reserved_room()

    def add_pill_slot_to(self, size_group: Gtk.SizeGroup):
        if self.pill_dock is None:
            return
        size_group.add_widget(self.pill_dock)
        # a hidden dock can still be mapped, so don't let the pill relayout it
        self.surface.connect("map", lambda *_: size_group.add_widget(self.pill_dock))
        self.surface.connect(
            "unmap", lambda *_: size_group.remove_widget(self.pill_dock)
        )

    def _on_surface_allocated(self, *_):
        self.holes_start.sync_geometry()
        self.holes_end.sync_geometry()
        self._sync_pill_hole()
        self._check_insets()

    def _sync_pill_hole(self) -> None:
        if self.pill_hole is None or not self.pill_dock.get_mapped():
            return

        # mid transition the slot keeps its width and drifts with the stack's edge
        if not self._pill_is_docked or self.stack.get_transition_running():
            return

        along = self.surface.rect_along(self.pill_dock)
        if along is None:
            return

        # the pill drives this width as it animates, so follow it exactly
        start, size = along
        start -= PILL_HOLE_EXTRA
        size += 2 * PILL_HOLE_EXTRA
        current = self.pill_hole.current
        if (start, size) != (current.start, current.size):
            self.pill_hole.jump_to(start=start, size=size)
        if self.pill_hole.target.depth > 0:
            self.pill_hole.animate_to(depth=self.surface.hole_depth)

    def get_is_open(self):
        return self.is_open

    def set_pill_docked(self, docked: bool):
        self._pill_is_docked = docked

    # these run on every pill drag and resize, so only act on a change
    def override_close(self):
        if not self.placement.seats_pill or not self._pill_is_docked:
            return
        self._pill_is_docked = False
        self.stack.set_visible_child(self.compact)
        target = self.pill_hole.target
        self.pill_hole.animate_to(
            start=target.start + target.size / 2, size=0, depth=0, flare=0
        )

    def override_reset(self):
        if not self.placement.seats_pill or self._pill_is_docked:
            return
        # reopen around the centre the hole closed to
        target = self.pill_hole.target
        size = self.pill_dock.get_preferred_width().natural_width + 2 * PILL_HOLE_EXTRA
        self.pill_hole.animate_to(
            start=target.start + (target.size - size) / 2, size=size
        )
        self._pill_is_docked = True
        self.stack.set_visible_child(self.pill_slot)
        if self.is_open:
            self._apply_open_visual()
        else:
            self._apply_close_visual()

    def open(self):
        self.is_open = True
        if self._pill_is_docked:
            self._apply_open_visual()

    def close(self):
        self.is_open = False
        if self._pill_is_docked:
            self._apply_close_visual()

    def _apply_open_visual(self):
        if self.pill_hole is not None:
            self.pill_hole.animate_to(depth=self.surface.hole_depth, flare=HOLE_FLARE)

    def _apply_close_visual(self):
        if self.pill_hole is not None:
            self.pill_hole.animate_to(depth=0, flare=0)

    def toggle_visibility(self):
        if self._auto_hide is not None:
            self._auto_hide.toggle_pin()
        else:
            self.set_shown(not self.is_shown)

    def set_shown(self, is_shown: bool):
        if is_shown == self.is_shown:
            return
        self.is_shown = is_shown
        if self._auto_hide is not None:
            self._slide()
        elif IS_WAYLAND:
            # unmapping lets Hyprland draw it over fullscreen, hiding the child freezes it at 0px
            self.surface.set_child_visible(self.is_shown)
            self.exclusivity = "auto" if self.is_shown else "none"
            self.pass_through = not self.is_shown
        else:
            self.set_visible(self.is_shown)
        self._pill_ref.set_dock_visible(self.is_shown)
        self._check_insets()

    def _slide(self):
        self._sync_input_region()
        if self.is_shown:
            self.stack_under_pill()
            self.surface.set_child_visible(True)
        self._slide_animator.pause()
        self._slide_animator.min_value = self.surface.slide
        self._slide_animator.max_value = 0 if self.is_shown else 1
        self._slide_animator.play()

    def _sync_input_region(self, *_):
        region = None
        if not self.is_shown:
            region = cairo.Region(self.placement.edge_strip(self.surface.thickness))
        self.input_shape_combine_region(region)

    def stack_under_pill(self):
        # i3 shuffles its own windows around this one
        if not IS_WAYLAND:
            stack_below(self, self._pill_ref)

    def _on_slide_tick(self, slide: float):
        self.surface.set_slide(slide)
        if not IS_WAYLAND:
            shape_window(
                self, self.placement.visible_region(slide, *self.get_size())
            )

    def _on_slide_finished(self, *_):
        if not self.is_shown:
            self.surface.set_child_visible(False)  # no redraws while hidden
