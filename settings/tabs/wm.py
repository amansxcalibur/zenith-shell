from fabric.widgets.box import Box
from fabric.widgets.eventbox import EventBox

from utils.ui_scale import scaled
from utils.helpers import bind_group_toggle

from wm import get_wm, glass_mode

from ..state import state
from ..base import BaseWidget, LayoutBuilder

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # type: ignore

PREVIEW_SIZE = (scaled(432), scaled(270))  # 16:10, like a screen
UNMANAGED_GAP = 4


class WMTab(BaseWidget):
    def _build_ui(self):
        if not get_wm().is_detected:
            self.container = Box(
                orientation="v",
                children=LayoutBuilder.hint("No supported window manager detected"),
            )
            return

        # gaps and corners share a column, so their scales line up
        gap_labels = Gtk.SizeGroup.new(Gtk.SizeGroupMode.HORIZONTAL)

        right = Box(
            orientation="v",
            spacing=scaled(25),
            children=[
                self._create_gaps_group(gap_labels),
                self._create_screen_corners_group(gap_labels),
            ],
        )
        columns = Box(
            spacing=scaled(20),
            children=[self._create_borders_group(), right],
        )
        columns.set_homogeneous(True)

        self.container = Box(
            orientation="v",
            spacing=scaled(25),
            children=[self._create_preview(), columns],
        )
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
        self.preview.set_halign(Gtk.Align.CENTER)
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

    def _create_borders_group(self) -> EventBox:
        width_path = ["wm", "borders", "props", "border_width"]
        rows = [
            LayoutBuilder.row(
                "Width",
                LayoutBuilder.stepper_control(
                    0,
                    10,
                    1,
                    lambda value: self._update(width_path, value),
                    state.get(width_path),
                    unit="px",
                ),
            )
        ]
        if get_wm().can_round_corners:
            rows.append(
                self._create_scale_row(
                    "Radius", 0, 50, ["wm", "borders", "props", "corner_radius"]
                )
            )
        rows.append(
            self._create_switch_row(
                "Theme colors",
                ["wm", "borders", "theme_colors"],
                "Focused border uses your theme",
            )
        )
        if get_wm().can_use_smart_borders:
            rows.append(
                self._create_switch_row(
                    "Smart borders",
                    ["wm", "borders", "props", "smart_borders"],
                    "Hidden for a lone window",
                )
            )
        return self._create_group("Borders", ["wm", "borders", "enabled"], rows)

    def _create_gaps_group(self, labels: Gtk.SizeGroup) -> EventBox:
        rows = [
            self._create_scale_row(
                "Inner", 0, 50, ["wm", "gaps", "props", "inner"], labels
            ),
            self._create_scale_row(
                "Outer", 0, 50, ["wm", "gaps", "props", "outer"], labels
            ),
        ]
        return self._create_group("Gaps", ["wm", "gaps", "enabled"], rows)

    def _create_screen_corners_group(self, labels: Gtk.SizeGroup) -> EventBox:
        rows = [
            self._create_scale_row(
                "Radius", 0, 50, ["screen_corners", "props", "radius"], labels
            )
        ]
        return self._create_group("Screen corners", ["screen_corners", "enabled"], rows)

    def _create_group(self, title: str, switch_path: list, rows: list) -> EventBox:
        switch = self._create_switch(switch_path)
        switch.set_valign(Gtk.Align.CENTER)
        bind_group_toggle(switch, rows)
        return LayoutBuilder.section(
            title,
            LayoutBuilder.settings_list(rows, lambda row: row),
            switch=switch,
        )

    def _create_switch_row(
        self, title: str, state_path: list, hint: str | None = None
    ) -> Box:
        switch = self._create_switch(state_path)
        switch.set_valign(Gtk.Align.CENTER)
        return LayoutBuilder.row(title, switch, hint)

    def _create_scale_row(
        self,
        title: str,
        min_val: int,
        max_val: int,
        state_path: list,
        labels: Gtk.SizeGroup | None = None,
    ) -> Box:
        scale = self._create_scale(
            title, min_val, max_val, state_path, label_group=labels
        )
        scale.set_valign(Gtk.Align.CENTER)
        return Box(style_classes=["settings-item", "settings-row"], children=scale)

    def _create_scale(
        self,
        label: str,
        min_val: int,
        max_val: int,
        state_path: list,
        **scale_kwargs,
    ):
        def on_changed(scale):
            self._update(state_path, int(scale.get_value()))

        return LayoutBuilder.value_scale(
            label,
            min_val,
            max_val,
            on_changed,
            state.get(state_path),
            **scale_kwargs,
        )

    def _update(self, state_path: list, value: int):
        state.update(state_path, value)
        self._refresh_preview()

    def _create_switch(self, state_path: list) -> Gtk.Switch:
        return LayoutBuilder.switch(state_path, self._refresh_preview)

    def _focus(self, window, is_focused: bool = True):
        if is_focused:
            window.add_style_class("active")
        else:
            window.remove_style_class("active")
        self._style_preview_window(window)

    def _refresh_preview(self):
        if state.get(["wm", "gaps", "enabled"]):
            inner = state.get(["wm", "gaps", "props", "inner"])
            outer = state.get(["wm", "gaps", "props", "outer"])
        else:
            inner = outer = UNMANAGED_GAP
        has_corners = bool(state.get(["screen_corners", "enabled"]))
        # only the corners are ours, the WM draws gaps and borders unscaled
        screen_radius = scaled(state.get(["screen_corners", "props", "radius"]))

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
        if not state.get(["wm", "borders", "enabled"]):
            # the user's own config decides, so draw a placeholder
            window.set_style("border: 1px dashed var(--outline); border-radius: 0;")
            return

        width = state.get(["wm", "borders", "props", "border_width"])
        radius = state.get(["wm", "borders", "props", "corner_radius"])
        if not get_wm().can_round_corners:
            radius = 0

        if "active" not in window.get_style_context().list_classes():
            color = "var(--glass-edge)" if glass_mode() else "var(--surface-bright)"
        elif state.get(["wm", "borders", "theme_colors"]):
            color = "var(--primary)"
        else:
            color = "var(--outline)"
        window.set_style(f"border: {width}px solid {color}; border-radius: {radius}px;")
