import os

from fabric.widgets.box import Box
from fabric.widgets.label import Label
from fabric.widgets.button import Button

import icons

from services.metrics import has_battery

from utils.cursor import add_hover_cursor
from utils.helpers import bind_group_toggle
from utils.lock import get_available_external_locker

from widgets.wrap_box import WrapBox
from widgets.variable_font_label import VariableIconLabel

from ..state import state
from ..base import BaseWidget, LayoutBuilder

BACKLIGHT_DIR = "/sys/class/backlight"


def get_backlight_devices() -> list[str]:
    try:
        return sorted(os.listdir(BACKLIGHT_DIR))
    except OSError:
        return []


class SystemTab(BaseWidget):
    def _build_ui(self):
        self.container = Box(orientation="v", spacing=25)
        self.container.add(self._create_lock_screen_section())
        self.container.add(self._create_brightness_section())
        if has_battery():
            self.container.add(self._create_low_battery_section())
        self.container.add(self._create_notifications_section())

    def _create_lock_screen_section(self):
        options = [("zenith", "zenith-lock", icons.material.explosion)]
        if locker := get_available_external_locker():
            options.append((locker, locker, icons.material.editors_choice))
        return LayoutBuilder.section(
            "Lock screen",
            self._create_button_group(options, ["system", "LOCKSCREEN"]),
        )

    def _create_brightness_section(self):
        state_path = ["system", "BRIGHTNESS_DEV"]
        found = get_backlight_devices()
        devices = list(found)
        if (selected := state.get(state_path)) not in (*devices, "auto"):
            devices.append(selected)  # configured but not plugged in right now

        options = [("auto", "Automatic", icons.material.light_mode)]
        options += [(d, d, icons.material.brightness_high) for d in devices]
        body = [self._create_button_group(options, state_path)]
        if not found:
            body.append(LayoutBuilder.hint("No backlight found on this machine."))
        return LayoutBuilder.section("Brightness device", body)

    def _create_notifications_section(self):
        seconds_path = ["system", "NOTIFICATION_SECONDS"]
        duration = LayoutBuilder.value_slider(
            "Duration",
            2,
            30,
            lambda scale: state.update(seconds_path, int(scale.get_value())),
            state.get(seconds_path),
            unit="s",
        )
        return LayoutBuilder.section(
            "Notifications",
            [
                duration,
                LayoutBuilder.hint("Apps that ask for their own duration keep it."),
            ],
        )

    def _create_low_battery_section(self):
        warning_switch = LayoutBuilder.switch(["system", "LOW_BATTERY_WARNING"])

        percent_path = ["system", "LOW_BATTERY_PERCENT"]
        threshold = LayoutBuilder.value_slider(
            "Warn at",
            5,
            50,
            lambda scale: state.update(percent_path, int(scale.get_value())),
            state.get(percent_path),
            unit="%",
        )
        bind_group_toggle(warning_switch, [threshold])

        heading = LayoutBuilder.section_with_switch(
            "Low battery warning", warning_switch
        )
        return Box(orientation="v", spacing=10, children=[heading, threshold])

    def _create_button_group(self, options: list, state_path: list) -> WrapBox:
        selected = state.get(state_path)
        group = WrapBox(spacing=4)
        for index, (value, text, icon) in enumerate(options):
            button = self._create_group_button(value, text, icon.symbol(), state_path)
            if value == selected:
                button.add_style_class("active")
            if index == 0:
                button.add_style_class("first")
            if index == len(options) - 1:
                button.add_style_class("last")
            group.add(button)
        return group

    def _create_group_button(
        self, value: str, text: str, icon: str, state_path: list
    ) -> Button:
        return add_hover_cursor(
            Button(
                name="settings-button-group-btn",
                on_clicked=lambda b: self._on_option_picked(b, value, state_path),
                child=Box(
                    spacing=10,
                    h_align="start",
                    children=[
                        VariableIconLabel(icon_text=icon, font_size=17),
                        Label(label=text),
                    ],
                ),
            )
        )

    def _on_option_picked(self, button: Button, value: str, state_path: list):
        for sibling in button.get_parent().get_children():
            sibling.remove_style_class("active")
        button.add_style_class("active")
        state.update(state_path, value)
