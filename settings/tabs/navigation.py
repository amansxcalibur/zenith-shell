import re
from loguru import logger
from typing import ClassVar

from fabric.widgets.box import Box
from fabric.widgets.label import Label
from fabric.widgets.entry import Entry
from fabric.widgets.button import Button
from fabric.widgets.eventbox import EventBox
from fabric.core.service import Service, Signal

import icons

from config.config import config
from config.bindings import (
    build_resolved_binding_instances,
    find_keybinding_conflicts,
)

from utils.ui_scale import scaled, scale_css, scaled_font
from utils.helpers import format_accel_to_keybind

from widgets.variable_font_label import VariableIconLabel

from wm import get_wm
from wm.keys import MOD_CHOICES, ChordError, get_mod_choice, get_xkb, parse_chord

from ..state import state
from ..base import BaseWidget, SectionBuilderMixin, LayoutBuilder

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk  # type: ignore


class KeyBindingsTab(BaseWidget, SectionBuilderMixin):
    """Display i3 and module keybindings"""

    def _build_ui(self):
        self.container = Box(orientation="v", spacing=scaled(25))

        self.entries = {}
        self._rows = {}
        self._overrides = state.get(["bindings", "custom"]) or {}
        self._invalid = {}
        wm = get_wm()

        self._can_check_keys = get_xkb() is not None
        if not self._can_check_keys:
            self.container.add(
                Label(
                    markup="<span weight='bold' foreground='#e01b24'>Keybinds are locked:</span> "
                    "libxkbcommon wasn't found, so typed keys can't be checked. "
                    "Install it and reopen Settings",
                    line_wrap="word",
                    h_align="start",
                )
            )

        self.container.add(
            LayoutBuilder.section(
                f"{wm.label} Bindings",
                self._build_wm_rows()
                if wm.is_detected
                else [LayoutBuilder.hint("No supported window manager detected")],
            )
        )

        self.container.add(
            LayoutBuilder.section(
                "Module Bindings",
                [
                    self.build_section(
                        "Player",
                        config.get_all_scoped_bindings("player"),
                        self._create_btn_binding_row,
                    ),
                    self.build_section(
                        "Wifi",
                        config.get_all_scoped_bindings("wifi"),
                        self._create_btn_binding_row,
                    ),
                    self.build_section(
                        "Wallpaper",
                        config.get_all_scoped_bindings("wallpaper"),
                        self._create_btn_binding_row,
                    ),
                    self.build_section(
                        "Launcher",
                        config.get_all_scoped_bindings("launcher"),
                        self._create_btn_binding_row,
                    ),
                    self.build_section(
                        "Clipboard",
                        config.get_all_scoped_bindings("clipboard"),
                        self._create_btn_binding_row,
                    ),
                    self.build_section(
                        "Notifications",
                        config.get_all_scoped_bindings("notifications"),
                        self._create_btn_binding_row,
                    ),
                ],
            )
        )

        self.check_wm_conflicts()

    def _build_wm_rows(self) -> list:
        return [
            self.build_section(None, [None], self._create_mod_row),
            Label(
                markup=self._get_note_markup(),
                line_wrap="word",
                h_align="start",
                style=scale_css("margin-top: 6px;"),
            ),
            self.build_section(
                None,
                config.get_all_scoped_bindings("wm"),
                self._create_entry_binding_row,
            ),
        ]

    def _create_mod_row(self, _):
        current = get_mod_choice(state.get(["bindings", "mod"]))
        buttons = Box(spacing=scaled(4))
        for index, mod in enumerate(MOD_CHOICES):
            button = LayoutBuilder.group_button(
                Label(label=mod),
                lambda b, m=mod: self._on_mod_clicked(m, b),
                index,
                len(MOD_CHOICES),
            )
            if mod == current:
                button.add_style_class("active")
            buttons.add(button)

        return Box(
            style_classes=["settings-item", "settings-row"],
            spacing=scaled(10),
            children=[
                VariableIconLabel(
                    icon_text=icons.material.keyboard.symbol(),
                    font_size=scaled_font(17),
                    h_expand=False,
                ),
                Box(
                    orientation="v",
                    h_expand=True,
                    v_align="center",
                    children=[
                        Label(label="Modifier", h_align="start"),
                        Label(
                            label="What Mod means in the bindings below",
                            style_classes="module-hint",
                            h_align="start",
                        ),
                    ],
                ),
                buttons,
            ],
        )

    def _on_mod_clicked(self, mod, button):
        LayoutBuilder.set_active(button)
        state.update(["bindings", "mod"], mod)
        self._refresh_conflicts()

    @staticmethod
    def _get_note_markup() -> str:
        def literal(text):
            return f"<span alpha='100%'>{text}</span>"

        modifiers = ", ".join(
            literal(mod) for mod in ("Mod", "Super", "Alt", "Ctrl", "Shift")
        )
        return (
            "<span weight='bold' foreground='#3584e4'>Note:</span> "
            f"<span alpha='70%'>Type them like {literal('Mod+Shift+n')}. "
            f"Modifiers: {modifiers}</span>"
        )

    def _create_entry_binding_row(self, binding):
        entry = Entry(
            name="settings-entry", style_classes=["roboto-flex"], h_expand=True
        )
        entry.set_text(self._get_binding_key(binding))
        entry.set_sensitive(self._can_check_keys)
        entry.set_width_chars(0)
        entry.set_can_focus(True)
        self.entries[binding.action] = entry

        self._update_entry_width(entry)

        value_box = Box(
            name="settings-entry-container",
            style_classes="settings-value",
            children=entry,
        )
        value_box.set_can_focus(False)

        event_box = EventBox(
            child=value_box, events=["button-press", "enter-notify", "leave-notify"]
        )
        event_box.set_can_focus(False)

        entry.connect("changed", lambda w: self._on_entry_binding_changed(binding, w))
        entry.connect(
            "focus-out-event", lambda w, *_: self._on_binding_blur(binding, w)
        )
        event_box.connect(
            "button-press-event",
            lambda *_: (entry.grab_focus(), entry.set_position(-1)),
        )
        event_box.connect("enter-notify-event", self._handle_hover, value_box, True)
        event_box.connect("leave-notify-event", self._handle_hover, value_box, False)

        return self._create_binding_row(binding, event_box)

    def _create_btn_binding_row(self, binding):
        binding_btn = ShortcutButton(
            shortcut_id=binding.action,
            name="settings-entry-container",
            style_classes=["roboto-flex", "settings-value"],
            label=format_accel_to_keybind(self._get_binding_key(binding)),
        )
        binding_btn.connect(
            "binding-changed",
            lambda btn, new_binding: self._on_binding_changed(binding, new_binding),
        )

        return self._create_binding_row(binding, binding_btn)

    def _create_binding_row(self, binding, value_widget):
        conflict_hint = Label(
            style_classes="binding-conflict-hint", h_align="start", visible=False
        )
        conflict_hint.set_no_show_all(True)

        row = Box(
            style_classes=["settings-item", "settings-row"],
            spacing=scaled(10),
            children=[
                VariableIconLabel(
                    icon_text=binding.icon or "\ue11f",
                    font_size=scaled_font(17),
                    h_expand=False,
                ),
                Box(
                    orientation="v",
                    h_expand=True,
                    v_align="center",
                    children=[
                        Label(label=binding.title, h_align="start"),
                        conflict_hint,
                    ],
                ),
                value_widget,
            ],
        )
        self._rows[binding.action] = (row, conflict_hint)
        return row

    def get_first_conflict_row(self):
        # rows are stored in display order
        for row, conflict_hint in self._rows.values():
            if conflict_hint.get_visible():
                return row
        return None

    def check_wm_conflicts(self):
        """Ask the WM about the saved config, then highlight the rows it names."""
        wm = get_wm().name
        found = get_wm().find_conflicts()
        self._wm_conflicts = {}
        for binding in build_resolved_binding_instances(state.get(["bindings"]) or {})[
            "wm"
        ].values():
            for conflict in found:
                others = [c for c in conflict.commands if binding.command not in c]
                if len(others) < len(conflict.commands):
                    hint = f"Also bound in your {wm} config"
                    if others:
                        hint += f": {self._short_command(others[0])}"
                    self._wm_conflicts[binding.action] = (binding.key, hint)
        self._refresh_conflicts()
        return found

    @staticmethod
    def _short_command(command: str) -> str:
        command = re.sub(r"^exec\s+(--\S+\s+)*", "", command)
        return command if len(command) <= 40 else f"{command[:39]}…"

    def _refresh_conflicts(self):
        bindings = state.get(["bindings"]) or {}
        hints = {}
        for group in find_keybinding_conflicts(bindings):
            for binding in group:
                titles = [other.title for other in group if other is not binding]
                hints[binding.action] = f"Also used by {', '.join(titles)}"

        hints.update(self._invalid)

        current = build_resolved_binding_instances(bindings)["wm"]
        for action, (key, hint) in self._wm_conflicts.items():
            # A changed key can't be judged until it is saved and checked again
            if current[action].key == key:
                hints.setdefault(action, hint)

        for action, (row, conflict_hint) in self._rows.items():
            hint = hints.get(action)
            if hint:
                row.add_style_class("binding-conflict")
                conflict_hint.set_label(hint)
            else:
                row.remove_style_class("binding-conflict")
            conflict_hint.set_visible(bool(hint))

    def _handle_hover(self, widget, event, target: Entry, is_enter):
        if event.detail != Gdk.NotifyType.INFERIOR:
            if is_enter:
                target.add_style_class("hovered-entry")
            else:
                target.remove_style_class("hovered-entry")
        return False

    def _update_entry_width(self, entry):
        layout = entry.get_layout()
        text_width, _text_height = layout.get_pixel_size()
        # padding for entry cursor
        padding = 1
        new_width = text_width + padding

        entry.set_size_request(new_width, -1)

    def _get_binding_key(self, binding):
        return self._overrides.get(binding.action, binding.key)

    def _get_staged_key(self, binding):
        return state.get(["bindings", "wm", binding.action]) or binding.key

    def _on_entry_binding_changed(self, binding, widget: Entry):
        self._update_entry_width(widget)
        text = widget.get_text().strip()
        if not text:
            return
        try:
            chord = parse_chord(text)
        except ChordError as e:
            self._invalid[binding.action] = str(e)
            self._refresh_conflicts()
            return
        self._invalid.pop(binding.action, None)
        self._on_binding_changed(binding, str(chord))

    def _on_binding_changed(self, binding, value: str):
        if not value:
            return

        if value == binding.key:
            self._clear_binding_override(binding)
            return

        self._set_binding_override(binding, value)

    def _on_binding_blur(self, binding, widget):
        text = widget.get_text().strip()
        if not text:
            widget.set_text(binding.key)
            self._update_entry_width(widget)
            self._clear_binding_override(binding)
        else:
            staged = self._get_staged_key(binding)
            if text != staged:
                widget.set_text(staged)

    def _set_binding_override(self, binding, value: str):
        self._overrides[binding.action] = value
        self._stage_binding(binding, value)

    def _clear_binding_override(self, binding):
        self._overrides.pop(binding.action, None)
        self._stage_binding(binding, binding.key)

    def _stage_binding(self, binding, value: str):
        action = binding.action
        if binding.scope == "wm":
            state.update(["bindings", "wm", action], value)
        else:
            state.update(["bindings", "modules", binding.scope, action], value)
        self._refresh_conflicts()


class LauncherTab(BaseWidget, SectionBuilderMixin):
    def _build_ui(self):
        self.container = Box(orientation="v", spacing=scaled(25))

        modules = [
            {
                "module": "Dashboard",
                "text": ":d",
                "icon": icons.material.dashboard.symbol(),
            },
            {
                "module": "Wallpaper",
                "text": ":w",
                "icon": icons.material.wallpaper.symbol(),
            },
            {"module": "Player", "text": ":u", "icon": icons.material.disc.symbol()},
            {"module": "Power", "text": ":p", "icon": icons.material.power.symbol()},
            {
                "module": "Clipboard",
                "text": ":c",
                "icon": icons.material.content_copy.symbol(),
            },
            {
                "module": "Zenith Settings",
                "text": ":s",
                "icon": icons.material.settings.symbol(),
            },
        ]

        self.container.add(
            LayoutBuilder.section(
                "Launcher Integrated Modules",
                self.build_section(None, modules, self._create_binding_row),
            )
        )

    def _create_binding_row(self, binding):
        return Box(
            style_classes=["settings-item", "settings-row"],
            spacing=scaled(10),
            children=[
                VariableIconLabel(
                    icon_text=binding["icon"] or "\ue11f",
                    font_size=scaled_font(17),
                    h_expand=False,
                ),
                Label(label=binding["module"], h_expand=True, h_align="start"),
                Label(label=binding["text"], style_classes="settings-value"),
            ],
        )


class ShortcutButton(Button, Service):
    # from xkbcommon-keysyms.h
    MODIFIER_KEYVALS: ClassVar = {
        # Standard
        Gdk.KEY_Shift_L,
        Gdk.KEY_Shift_R,
        Gdk.KEY_Control_L,
        Gdk.KEY_Control_R,
        Gdk.KEY_Alt_L,
        Gdk.KEY_Alt_R,
        Gdk.KEY_Meta_L,
        Gdk.KEY_Meta_R,
        Gdk.KEY_Super_L,
        Gdk.KEY_Super_R,
        Gdk.KEY_Hyper_L,
        Gdk.KEY_Hyper_R,
        Gdk.KEY_Caps_Lock,
        Gdk.KEY_Shift_Lock,
        Gdk.KEY_Num_Lock,
        Gdk.KEY_Scroll_Lock,
        Gdk.KEY_Mode_switch,
        # ISO / international keyboards (AltGr etc.)
        Gdk.KEY_ISO_Level3_Shift,
        Gdk.KEY_ISO_Level3_Latch,
        Gdk.KEY_ISO_Level3_Lock,
        Gdk.KEY_ISO_Level5_Shift,
        Gdk.KEY_ISO_Level5_Latch,
        Gdk.KEY_ISO_Level5_Lock,
        Gdk.KEY_ISO_Group_Shift,
        Gdk.KEY_ISO_Group_Latch,
        Gdk.KEY_ISO_Group_Lock,
        Gdk.KEY_ISO_Next_Group,
        Gdk.KEY_ISO_Prev_Group,
    }

    @Signal
    def binding_changed(self, binding: str) -> None: ...

    def __init__(self, shortcut_id, **args):
        super().__init__(**args)
        self.shortcut_id = shortcut_id
        self.is_recording = False
        self.binding_string = self.get_label()

        self.connect("clicked", self._on_clicked)

    def _on_clicked(self, btn):
        if not self.is_recording:
            self.start_recording()

    def start_recording(self):
        self.is_recording = True
        self.set_label("Press shortcut")
        self.get_parent().add_style_class("binding-recording")

        self.grab_focus()

        window = self.get_toplevel()
        self.handler_id = window.connect("key-press-event", self._on_key_press)
        self.focus_out_id = self.connect("focus-out-event", self._on_focus_out)

    def _on_key_press(self, widget, event):
        keyval = event.keyval
        modifiers = event.state & Gtk.accelerator_get_default_mod_mask()

        if keyval in self.MODIFIER_KEYVALS:
            return True

        # Fallback: if modifiers is 0 and the key produced no usable
        # accelerator, it's likely an unrecognised modifier. Keep waiting
        accel_name = Gtk.accelerator_name(keyval, modifiers)
        if not accel_name and not modifiers:
            return True

        if not accel_name:
            accel_name = Gdk.keyval_name(keyval)

        display_name = format_accel_to_keybind(accel_name)

        self.set_label(display_name)
        self.stop_recording(accel_name)
        logger.info(f"Saved setting [{self.shortcut_id}]: {accel_name}")
        return True

    def stop_recording(self, binding):
        self._end_recording()
        self.binding_string = binding
        self.binding_changed(binding)

    def _on_focus_out(self, widget, event):
        self._end_recording()
        self.set_label(format_accel_to_keybind(self.binding_string))
        return False

    def _end_recording(self):
        self.is_recording = False
        self.get_toplevel().disconnect(self.handler_id)
        self.disconnect(self.focus_out_id)
        self.get_parent().remove_style_class("binding-recording")
