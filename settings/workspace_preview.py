import cairo

from fabric.widgets.box import Box

from expressive_shapes.shapes.shape_presets import flower

from modules.core.bottom.dock.placement import (
    MODULE_SIZE,
    edge_band,
)
from modules.core.bottom.dock.surface import trace_inner_edge, trace_silhouette
from modules.workspaces.app_icons import get_app_icon_surface
from modules.workspaces.occupied_backdrop import OccupiedBackdrop
from modules.workspaces.workspace_button import WorkspaceButton

from utils.ui_scale import scaled

from widgets.graphs import rounded_rect, theme_color
from widgets.glass_preview import blur, get_shape_polygon, saturate

from .state import state
from .scale_preview import FLOWER_CENTER, FRAME_RADIUS, GLASS_TINT_ALPHA, trace_centered

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk  # type: ignore

BUTTON_COUNT = 6
NO_ICON_APP = ""  # a window the icon lookup can't resolve
CYCLE_MS = 1800
PREVIEW_HEIGHT = scaled(120)
FLOWER_SIZE = scaled(220)


class DockBackdrop(Gtk.DrawingArea):
    def __init__(self, is_glass: bool):
        super().__init__()
        self.is_glass = is_glass
        self.flower = get_shape_polygon(flower)
        self.set_size_request(-1, PREVIEW_HEIGHT)
        self.connect("style-updated", lambda *_: self.queue_draw())

    def set_glass(self, is_glass: bool):
        self.is_glass = is_glass
        self.queue_draw()

    def do_draw(self, cr: cairo.Context) -> bool:
        width, height = self.get_allocated_width(), self.get_allocated_height()
        scale = self.get_scale_factor()
        backdrop = self.render_backdrop(width, height, scale)
        blurred = blur(backdrop) if self.is_glass else None
        for surface in filter(None, (backdrop, blurred)):
            surface.set_device_scale(scale, scale)

        cr.push_group()  # clipping each layer would leave a fringe on the corners
        cr.set_source_surface(backdrop, 0, 0)
        cr.paint()
        self.draw_dock(cr, width, height, blurred)
        cr.pop_group_to_source()
        rounded_rect(cr, 0, 0, width, height, FRAME_RADIUS)
        cr.fill()
        return False

    def render_backdrop(self, width: int, height: int, scale: int):
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width * scale, height * scale)
        cr = cairo.Context(surface)
        cr.scale(scale, scale)
        Gdk.cairo_set_source_rgba(cr, saturate(theme_color(self, "primary-fixed-dim")))
        cr.paint()
        x, y = FLOWER_CENTER
        cr.translate(x * width, y * height)
        trace_centered(cr, self.flower, FLOWER_SIZE)
        Gdk.cairo_set_source_rgba(cr, saturate(theme_color(self, "tertiary-fixed-dim")))
        cr.fill()
        return surface

    def draw_dock(self, cr, width: int, height: int, blurred):
        thickness = get_dock_thickness()
        dock_top = height - thickness

        cr.save()
        cr.translate(0, dock_top)
        if blurred or state.get(["bar", "BORDER"]):
            trace_inner_edge(cr, width, [])
            Gdk.cairo_set_source_rgba(cr, theme_color(self, "outline-variant"))
            cr.set_line_width(scaled(2))  # the dock covers the inner half
            cr.stroke()
        trace_silhouette(cr, width, thickness, [])
        cr.restore()  # the path keeps its device coordinates

        cr.save()
        cr.clip()
        if blurred:
            cr.set_source_surface(blurred, 0, 0)
            cr.paint()
            tint = theme_color(self, "glass-tint")
            cr.set_source_rgba(tint.red, tint.green, tint.blue, GLASS_TINT_ALPHA)
        else:
            Gdk.cairo_set_source_rgba(cr, theme_color(self, "shadow"))
        cr.paint()
        cr.restore()


def get_dock_gap() -> int:
    return scaled(state.get(["bar", "PADDING"]))


def get_dock_thickness() -> int:
    padding = state.get(["bar", "PADDING"])
    return MODULE_SIZE + 2 * get_dock_gap() + edge_band(padding)


class WorkspacePreview(Gtk.Overlay):
    def __init__(self, is_glass: bool, show_icons: bool):
        super().__init__()
        self.show_icons = show_icons
        self.current = 0

        self.dock = DockBackdrop(is_glass)
        self.buttons = [WorkspaceButton(id=i + 1) for i in range(BUTTON_COUNT)]
        self.apps = self.pick_sample_apps()
        self.backdrop = OccupiedBackdrop(
            Box(name="workspaces", children=self.buttons), lambda: self.buttons
        )
        module = Box(
            name="workspaces-container",
            style_classes="with-icons",
            h_align="center",
            v_align="end",
            size=(-1, MODULE_SIZE),
            children=self.backdrop,
        )
        module.set_margin_bottom(
            get_dock_thickness() - get_dock_gap() - MODULE_SIZE
        )  # as high as the dock modules sit

        self.add(self.dock)
        self.add_overlay(module)

        self.apply_icons()
        self.buttons[0].active = True
        self.timer = GLib.timeout_add(CYCLE_MS, self.activate_next)
        self.connect("destroy", lambda *_: GLib.source_remove(self.timer))

    def set_glass(self, is_glass: bool):
        self.dock.set_glass(is_glass)

    def set_show_icons(self, show_icons: bool):
        self.show_icons = show_icons
        self.apply_icons()

    @staticmethod
    def pick_sample_apps() -> list[str | None]:
        apps = []
        for info in Gio.AppInfo.get_all():
            app_id = (info.get_id() or "").removesuffix(".desktop")
            if info.should_show() and get_app_icon_surface(app_id):
                apps.append(app_id)
            if len(apps) == 2:
                break
        apps += [NO_ICON_APP] * (2 - len(apps))
        return [None, *apps, NO_ICON_APP, None, None]

    def apply_icons(self):
        for button, app in zip(self.buttons, self.apps):
            button.set_app(app if self.show_icons else None)
            button.empty = app is None
        shown = {b.id for b, app in zip(self.buttons, self.apps) if app is not None}
        self.backdrop.set_occupied(shown if self.show_icons else set())

    def activate_next(self):
        self.buttons[self.current].active = False
        self.current = (self.current + 1) % BUTTON_COUNT
        self.buttons[self.current].active = True
        return True
