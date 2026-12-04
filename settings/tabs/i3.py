from fabric.widgets.box import Box
from fabric.widgets.label import Label
from fabric.widgets.eventbox import EventBox

from utils.helpers import bind_group_toggle

from wm import get_wm, glass_mode

from ..state import state
from ..base import BaseWidget, LayoutBuilder

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # type: ignore

PREVIEW_SIZE = (288, 180)  # 16:10, like a screen
UNMANAGED_GAP = 4


class I3Tab(BaseWidget):
    def _build_ui(self):
        self.container = Box(orientation="v", spacing=25)
        corners = self._create_screen_corners_section()
        corners.set_hexpand(True)
        self.container.add(Box(spacing=24, children=[self._create_preview(), corners]))
        self.container.add(self._create_windows_section())
        self._refresh_preview()

    def _create_preview(self) -> Box:
        self.preview_windows = [
            self._create_preview_window(is_active=True),
            self._create_preview_window(is_active=False),
            self._create_preview_window(is_active=False),
        ]
        self.preview_stack = Box(
            orientation="v",
            h_expand=True,
            v_expand=True,
            children=self.preview_windows[1:],
        )
        self.preview = Box(
            name="wm-preview",
            size=PREVIEW_SIZE,
            children=[self.preview_windows[0], self.preview_stack],
        )
        return self.preview

    def _create_preview_window(self, is_active: bool) -> EventBox:
        window = Box(
            name="i3-settings-demo-window",
            style_classes=["active"] if is_active else [],
            h_expand=True,
            v_expand=True,
        )
        event_box = EventBox(child=window, h_expand=True, v_expand=True)
        event_box.connect("enter-notify-event", lambda *_: self._focus(window))
        event_box.connect("leave-notify-event", lambda *_: self._focus(window, False))
        return event_box

    def _create_windows_section(self):
        # each column lines up its own sliders, not the other column's
        border_labels = Gtk.SizeGroup.new(Gtk.SizeGroupMode.HORIZONTAL)
        gap_labels = Gtk.SizeGroup.new(Gtk.SizeGroupMode.HORIZONTAL)

        borders_switch = self._create_switch(["i3", "borders", "enabled"])
        border_controls = [
            self._create_slider(
                "Border width",
                0,
                10,
                ["i3", "borders", "props", "border_width"],
                label_group=border_labels,
            )
        ]
        if get_wm().can_round_corners:
            border_controls.append(
                self._create_slider(
                    "Corner radius",
                    0,
                    50,
                    ["i3", "borders", "props", "corner_radius"],
                    label_group=border_labels,
                )
            )
        border_controls += [
            self._create_option_row(
                "Use theme colors",
                ["i3", "borders", "theme_colors"],
                "Focused border uses your theme",
            ),
            self._create_option_row(
                "Smart borders",
                ["i3", "borders", "props", "smart_borders"],
                "No border when a window is alone",
            ),
        ]
        bind_group_toggle(borders_switch, border_controls)

        gaps_switch = self._create_switch(["i3", "gaps", "enabled"])
        gap_controls = [
            self._create_slider(
                "Inner", 0, 50, ["i3", "gaps", "props", "inner"], label_group=gap_labels
            ),
            self._create_slider(
                "Outer", 0, 50, ["i3", "gaps", "props", "outer"], label_group=gap_labels
            ),
        ]
        bind_group_toggle(gaps_switch, gap_controls)

        columns = Box(
            spacing=30,
            children=[
                self._create_group(
                    "Borders",
                    borders_switch,
                    border_controls,
                    "Let Zenith manage window borders",
                ),
                self._create_group(
                    "Gaps",
                    gaps_switch,
                    gap_controls,
                    "Let Zenith manage window gaps",
                ),
            ],
        )
        columns.set_homogeneous(True)
        return LayoutBuilder.section("Windows", columns)

    def _create_screen_corners_section(self) -> Box:
        corners_switch = self._create_switch(["screen_corners", "enabled"])
        radius_slider = self._create_slider(
            "Radius", 0, 50, ["screen_corners", "props", "radius"], label_width=60
        )
        bind_group_toggle(corners_switch, [radius_slider])
        return Box(
            orientation="v",
            spacing=10,
            v_align="start",
            children=[
                LayoutBuilder.section_with_switch("Screen corners", corners_switch),
                radius_slider,
            ],
        )

    def _create_group(
        self, title: str, switch: Gtk.Switch, controls: list, description: str
    ) -> Box:
        heading = Box(
            orientation="v",
            spacing=2,
            h_expand=True,
            children=[
                Label(label=title, style_classes="section-subheading", h_align="start"),
                LayoutBuilder.hint(description),
            ],
        )
        return Box(
            orientation="v",
            spacing=10,
            v_align="start",
            children=[Box(spacing=10, children=[heading, switch]), *controls],
        )

    def _create_option_row(
        self, label: str, state_path: list, description: str | None = None
    ) -> Box:
        text = Box(
            orientation="v",
            spacing=2,
            h_expand=True,
            children=[Label(label=label, h_align="start")],
        )
        if description:
            text.add(LayoutBuilder.hint(description))
        return Box(spacing=10, children=[text, self._create_switch(state_path)])

    def _create_slider(
        self,
        label: str,
        min_val: int,
        max_val: int,
        state_path: list,
        **slider_kwargs,
    ):
        def on_changed(scale):
            state.update(state_path, int(scale.get_value()))
            self._refresh_preview()

        return LayoutBuilder.value_slider(
            label,
            min_val,
            max_val,
            on_changed,
            state.get(state_path),
            **slider_kwargs,
        )

    def _create_switch(self, state_path: list) -> Gtk.Switch:
        return LayoutBuilder.switch(state_path, self._refresh_preview)

    def _focus(self, window, is_focused: bool = True):
        if is_focused:
            window.add_style_class("active")
        else:
            window.remove_style_class("active")
        self._style_preview_window(window)

    def _refresh_preview(self):
        if state.get(["i3", "gaps", "enabled"]):
            inner = state.get(["i3", "gaps", "props", "inner"])
            outer = state.get(["i3", "gaps", "props", "outer"])
        else:
            inner = outer = UNMANAGED_GAP
        has_corners = bool(state.get(["screen_corners", "enabled"]))
        screen_radius = state.get(["screen_corners", "props", "radius"])

        self.preview.set_spacing(inner)
        self.preview_stack.set_spacing(inner)
        # set_style replaces the whole string, so padding and radius go together
        self.preview.set_style(
            f"padding: {outer}px;"
            f"border-radius: {screen_radius if has_corners else 0}px;"
        )
        for event_box in self.preview_windows:
            self._style_preview_window(event_box.get_child())

    def _style_preview_window(self, window):
        if not state.get(["i3", "borders", "enabled"]):
            # the user's own config decides, so draw a placeholder
            window.set_style("border: 1px dashed var(--outline); border-radius: 0;")
            return

        width = state.get(["i3", "borders", "props", "border_width"])
        radius = state.get(["i3", "borders", "props", "corner_radius"])
        if not get_wm().can_round_corners:
            radius = 0

        if "active" not in window.get_style_context().list_classes():
            color = "var(--glass-edge)" if glass_mode() else "var(--surface-bright)"
        elif state.get(["i3", "borders", "theme_colors"]):
            color = "var(--primary)"
        else:
            color = "var(--outline)"
        window.set_style(f"border: {width}px solid {color}; border-radius: {radius}px;")
