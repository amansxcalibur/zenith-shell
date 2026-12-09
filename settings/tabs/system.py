import os

from fabric.widgets.box import Box
from fabric.widgets.entry import Entry
from fabric.widgets.label import Label
from fabric.widgets.stack import Stack
from fabric.widgets.button import Button
from fabric.widgets.overlay import Overlay
from fabric.widgets.eventbox import EventBox

import icons

from config.config import DEFAULTS

from services.metrics import has_battery

from utils.scale import scaled
from utils.cursor import add_hover_cursor
from utils.helpers import bind_group_toggle
from utils.lock import get_available_external_locker

from widgets.variable_font_label import VariableIconLabel

from ..state import state
from ..base import BaseWidget, LayoutBuilder
from ..location_panel import AUTO_LOCATION, LocationPanel

from gi.repository import Gtk, GLib  # type: ignore

BACKLIGHT_DIR = "/sys/class/backlight"


def get_backlight_devices() -> list[str]:
    try:
        return sorted(os.listdir(BACKLIGHT_DIR))
    except OSError:
        return []


class SystemTab(BaseWidget):
    def _build_ui(self):
        sections = Box(orientation="v", spacing=scaled(25))
        sections.add(self._create_general_section())
        if has_battery():
            sections.add(self._create_battery_section())
        sections.add(self._create_notifications_section())
        sections.add(self._create_clipboard_section())
        sections.add(self._create_weather_section())

        # floats over the page, so opening it doesn't push rows
        page = EventBox(child=sections)
        page.connect("button-press-event", lambda *_: self.location_panel.close())
        self.container = Overlay(child=page, overlays=self.location_panel)
        self.container.connect("get-child-position", self._place_location_panel)

    def _create_general_section(self):
        lockers = [("zenith", "zenith-lock")]
        if locker := get_available_external_locker():
            lockers.append((locker, locker))

        path = ["system", "BRIGHTNESS_DEV"]
        found = get_backlight_devices()
        devices = list(found)
        if (selected := state.get(path)) not in (*devices, "auto"):
            devices.append(selected)  # configured but not plugged in right now
        backlights = [("auto", "Automatic")] + [(d, d) for d in devices]

        return self._create_section(
            "General",
            [
                self._create_row(
                    icons.material.lock,
                    "Lock screen",
                    self._create_button_group(lockers, ["system", "LOCKSCREEN"]),
                ),
                self._create_row(
                    icons.material.brightness_high,
                    "Brightness device",
                    self._create_button_group(backlights, path),
                    "" if found else "No backlight found on this machine",
                ),
            ],
        )

    def _create_battery_section(self):
        warning_switch = LayoutBuilder.switch(["battery", "warning"])
        warning_switch.set_valign(Gtk.Align.CENTER)
        level_rows = self._create_level_rows()
        bind_group_toggle(warning_switch, level_rows)
        return self._create_section(
            "Battery",
            [
                self._create_row(
                    icons.material.notifications,
                    "Low battery warning",
                    warning_switch,
                    "The percentage is added to each message",
                ),
                *level_rows,
            ],
        )

    def _create_level_rows(self) -> list[Box]:
        low_path = ["battery", "low", "percent"]
        critical_path = ["battery", "critical", "percent"]
        # critical has to stay under low, or low never fires
        low = max(2, min(100, state.get(low_path)))
        critical = max(1, min(low - 1, state.get(critical_path)))

        low_stepper = LayoutBuilder.stepper_control(
            critical + 1, 100, 5, lambda v: on_level_changed(low_path, v), low, "%"
        )
        critical_stepper = LayoutBuilder.stepper_control(
            1, low - 1, 1, lambda v: on_level_changed(critical_path, v), critical, "%"
        )

        def on_level_changed(path: list, value: int):
            state.update(path, value)
            critical_stepper.set_range(1, low_stepper.value - 1)
            low_stepper.set_range(critical_stepper.value + 1, 100)

        return [
            self._create_row(icon, title, stepper, self._create_message_hint(level))
            for icon, title, level, stepper in (
                (icons.material.battery, "Low", "low", low_stepper),
                (icons.material.warning, "Critical", "critical", critical_stepper),
            )
        ]

    def _create_message_hint(self, level: str) -> Stack:
        path = ["battery", level, "message"]
        default = DEFAULTS["battery"][level]["message"]
        shown = Label(style_classes="module-hint", ellipsization="end")
        pencil = VariableIconLabel(
            icon_text=icons.material.edit_material.symbol(),
            font_size=12,
            style_classes="module-hint",
        )
        button = add_hover_cursor(
            Button(
                name="battery-message",
                h_align="start",
                child=Box(spacing=scaled(4), children=[shown, pencil]),
            )
        )
        entry = Entry(name="battery-message-entry", h_expand=True)
        stack = Stack(
            transition_type="crossfade",
            transition_duration=100,
            children=[button, entry],
        )
        stack.set_hhomogeneous(False)
        stack.set_vhomogeneous(False)

        def show_message():
            message = state.get(path) or default
            shown.set_label(f"\u201c{message}\u201d")
            button.set_tooltip_text(message)
            stack.set_visible_child(button)

        def edit(*_):
            entry.set_text(state.get(path) or default)
            stack.set_visible_child(entry)
            entry.grab_focus()

        def commit(*_):
            if stack.get_visible_child() is entry:
                state.update(path, entry.get_text().strip())
                show_message()
            return False

        button.connect("clicked", edit)
        entry.connect("activate", commit)
        entry.connect("focus-out-event", commit)
        show_message()
        return stack

    def _create_notifications_section(self):
        path = ["system", "NOTIFICATION_SECONDS"]
        return self._create_section(
            "Notifications",
            [
                self._create_row(
                    icons.material.schedule,
                    "Duration",
                    LayoutBuilder.stepper_control(
                        1,
                        60,
                        1,
                        lambda value: state.update(path, value),
                        state.get(path),
                        unit="s",
                    ),
                    "Apps that ask for their own duration keep it",
                ),
            ],
        )

    def _create_clipboard_section(self):
        clear_switch = LayoutBuilder.switch(["clipboard", "auto_clear"])
        clear_switch.set_valign(Gtk.Align.CENTER)
        save_switch = LayoutBuilder.switch(["clipboard", "save_history"])
        save_switch.set_valign(Gtk.Align.CENTER)

        path = ["clipboard", "clear_after_minutes"]
        durations = [(15, "15 min"), (60, "1 hour"), (1440, "1 day"), (10080, "1 week")]
        if (selected := state.get(path)) not in dict(durations):
            durations.append((selected, f"{selected} min"))  # set by hand
        duration_row = self._create_row(
            icons.material.schedule,
            "Clear after",
            self._create_button_group(durations, path),
            "Copying an item again restarts its timer",
        )
        bind_group_toggle(clear_switch, [duration_row])

        return self._create_section(
            "Clipboard",
            [
                self._create_row(
                    icons.material.history,
                    "Keep history across restarts",
                    save_switch,
                    "Off forgets everything when the shell starts",
                ),
                self._create_row(
                    icons.material.delete_sweep,
                    "Auto clear",
                    clear_switch,
                    "Removes items from the history once they get old",
                ),
                duration_row,
            ],
        )

    def _create_weather_section(self):
        units = [("celsius", "Celsius"), ("fahrenheit", "Fahrenheit")]
        self.location_panel = LocationPanel(
            state.get(["weather", "location"]) or AUTO_LOCATION
        )
        self.location_panel.connect("picked", self._on_location_picked)
        self.location_panel.connect(
            "resting-clicked", lambda *_: self._toggle_location_panel()
        )
        self.location_panel.connect(
            "collapsed", lambda *_: GLib.idle_add(self._fit_location_anchor)
        )
        # too small if measured before the css lands
        self.location_panel.resting.connect(
            "style-updated", lambda *_: GLib.idle_add(self._fit_location_anchor)
        )
        self.location_anchor = Box(v_align="center")
        self._fit_location_anchor()

        return self._create_section(
            "Weather",
            [
                self._create_row(
                    icons.material.device_thermostat,
                    "Unit",
                    self._create_button_group(units, ["weather", "unit"]),
                ),
                self._create_row(
                    icons.material.location_on,
                    "Location",
                    self.location_anchor,
                    "Automatic goes by your IP address",
                ),
            ],
        )

    def _toggle_location_panel(self):
        if self.location_panel.is_open:
            self.location_panel.close()
        else:
            self.location_panel.open()

    def _on_location_picked(self, panel: LocationPanel, key: str):
        state.update(["weather", "location"], panel.get_location(key))
        panel.close(key)

    def _fit_location_anchor(self) -> bool:
        width, height = self.location_panel.get_rest_size()
        inset = 2 * scaled(LocationPanel.PADDING)
        self.location_anchor.set_size_request(width - inset, height - inset)
        return False

    def _place_location_panel(self, overlay, widget, rect) -> bool:
        if widget is not self.location_panel:
            return False
        coords = self.location_anchor.translate_coordinates(overlay, 0, 0)
        if coords is None:
            return False
        _, natural = widget.get_preferred_size()
        rect.width, rect.height = natural.width, natural.height
        # the panel's padding hangs over the slot's edge
        pad = scaled(LocationPanel.PADDING)
        rect.x = (
            coords[0] + self.location_anchor.get_allocated_width() + pad - rect.width
        )
        rect.y = (
            coords[1] + self.location_anchor.get_allocated_height() + pad - rect.height
        )
        return True

    @staticmethod
    def _create_section(heading: str, rows: list) -> Box:
        return LayoutBuilder.section(
            heading, LayoutBuilder.settings_list(rows, lambda row: row)
        )

    @staticmethod
    def _create_row(icon, title: str, control, hint: str | Gtk.Widget = "") -> Box:
        text = Box(
            orientation="v",
            h_expand=True,
            v_align="center",
            children=[Label(label=title, h_align="start")],
        )
        if isinstance(hint, Gtk.Widget):
            text.add(hint)
        elif hint:
            text.add(Label(label=hint, style_classes="module-hint", h_align="start"))
        return Box(
            style_classes=["settings-item", "settings-row"],
            spacing=scaled(10),
            children=[
                VariableIconLabel(
                    icon_text=icon.symbol(), font_size=17, h_expand=False
                ),
                text,
                control,
            ],
        )

    def _create_button_group(self, options: list, path: list) -> Box:
        selected = state.get(path)
        group = Box(spacing=scaled(4), v_align="center")
        for index, (value, text) in enumerate(options):
            button = LayoutBuilder.group_button(
                Label(label=text),
                lambda b, v=value: self._on_option_picked(b, v, path),
                index,
                len(options),
            )
            if value == selected:
                button.add_style_class("active")
            group.add(button)
        return group

    @staticmethod
    def _on_option_picked(button: Button, value: str, path: list):
        LayoutBuilder.set_active(button)
        state.update(path, value)
