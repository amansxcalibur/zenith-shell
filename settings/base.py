from typing import Any
from dataclasses import dataclass
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable

from fabric.widgets.box import Box
from fabric.widgets.entry import Entry
from fabric.widgets.label import Label
from fabric.widgets.button import Button
from fabric.widgets.eventbox import EventBox

import icons

from utils.scale import scaled, scaled_font
from utils.cursor import add_hover_cursor

from widgets.clipping_box import ClippingBox
from widgets.gapped_slider import cut_slider_gap
from widgets.animated_scale import AnimatedScale
from widgets.variable_font_label import VariableFontLabel, VariableIconLabel

from .state import state

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib, Gdk  # type: ignore


class BaseWidget(ABC):
    def __init__(self):
        self.container = None
        self._build_ui()

    @abstractmethod
    def _build_ui(self): ...

    def get_widget(self):
        return self.container


class LayoutBuilder:
    def section(
        heading: str,
        body: Gtk.Widget | Iterable[Gtk.Widget],
        heading_size: float = scaled_font(18),
        orientation: str = "v",
        switch: Gtk.Switch | None = None,
    ) -> EventBox:
        box = Box(orientation=orientation, spacing=scaled(5))

        heading_label = VariableFontLabel(
            text=heading,
            style_classes="section-heading",
            h_align="start",
            slnt=0.0,
            wght=450,
            font_size=heading_size,
        )
        if switch is None:
            box.add(heading_label)
        else:
            heading_label.set_hexpand(True)
            box.add(Box(children=[heading_label, switch]))

        if isinstance(body, Gtk.Widget):
            box.add(body)
        else:
            for child in body:
                box.add(child)

        event_box = EventBox(child=box)

        event_box.add_events(
            Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK
        )

        anim_id = None
        current = {"wght": 450.0, "slnt": 0.0}
        target = {"wght": 450.0, "slnt": 0.0}

        STEP = 0.45  # speed (0-1)
        INTERVAL = 16  # ~60fps

        def animate():
            nonlocal anim_id

            done = True
            for k, val in current.items():
                delta = target[k] - val
                if abs(delta) > 0.5:
                    current[k] += delta * STEP
                    done = False
                else:
                    current[k] = target[k]

            heading_label.set_variations(
                wght=current["wght"],
                slnt=current["slnt"],
            )

            if done:
                anim_id = None
                return False

            return True

        def start_animation():
            nonlocal anim_id
            if anim_id is None:
                anim_id = GLib.timeout_add(INTERVAL, animate)

        def on_enter(_widget, _event):
            target["wght"] = 700.0
            target["slnt"] = -10.0
            start_animation()
            return False

        def on_leave(_widget, event):
            if event.detail == Gdk.NotifyType.INFERIOR:
                return False

            target["wght"] = 450.0
            target["slnt"] = 0.0
            start_animation()
            return False

        event_box.connect("enter-notify-event", on_enter)
        event_box.connect("leave-notify-event", on_leave)

        return event_box

    @staticmethod
    def switch(state_path: list, on_change: Callable | None = None) -> Gtk.Switch:
        switch = Gtk.Switch(active=bool(state.get(state_path)), name="matugen-switcher")
        switch.set_valign(Gtk.Align.START)

        def on_toggled(*_):
            state.update(state_path, switch.get_active())
            if on_change is not None:
                on_change()

        switch.connect("notify::active", on_toggled)
        return switch

    @staticmethod
    def hint(text: str = "") -> Label:
        label = Label(
            label=text, style_classes="module-hint", h_align="fill", line_wrap="word"
        )
        label.set_xalign(0)  # fabric's Label drops the xalign kwarg
        return label

    @staticmethod
    def row(title: str, control: Gtk.Widget, hint: str | None = None) -> Box:
        text = Box(
            orientation="v",
            h_expand=True,
            v_align="center",
            children=[Label(label=title, h_align="start")],
        )
        if hint:
            text.add(LayoutBuilder.hint(hint))
        return Box(
            style_classes=["settings-item", "settings-row"],
            spacing=scaled(10),
            children=[text, control],
        )

    @staticmethod
    def value_slider(
        label: str,
        min_val: float,
        max_val: float,
        callback: Callable | None = None,
        initial_val: float = 30,
        label_width: int = scaled(100),
        unit: str = "px",
        label_group: Gtk.SizeGroup | None = None,
    ) -> Box:
        value_label = Label(
            label=f"{int(initial_val)}{unit}", style_classes="slider-value-label"
        )
        value_label.set_xalign(1)
        name_label = Label(label=label, h_align="start")
        if label_group:
            label_group.add_widget(name_label)
        else:
            # fabric drops width_request
            name_label.set_size_request(label_width, -1)
        name_label.set_xalign(0)

        scale = AnimatedScale(
            name="slider-mui",
            orientation="h",
            h_expand=True,
            increments=(1, 1),
            min_value=min_val,
            max_value=max_val,
            value=initial_val,
        )
        scale.set_round_digits(0)  # whole pixels while dragging
        cut_slider_gap(scale, radius=scaled(5))

        def on_value_changed(s):
            val = int(s.get_value())
            value_label.set_label(f"{val}{unit}")
            if callback is not None and scale.get_mapped():
                callback(s)

        scale.connect("value-changed", on_value_changed)
        if callback is not None:
            scale.connect("map", lambda: callback(scale))

        return Box(
            h_expand=True,
            spacing=scaled(10),
            children=[
                name_label,
                scale,
                value_label,
            ],
        )

    @staticmethod
    def stepper_control(
        min_val: int,
        max_val: int,
        step: int,
        callback: Callable,
        initial_val: int,
        unit: str = "",
    ) -> "Stepper":
        return Stepper(min_val, max_val, step, callback, initial_val, unit)

    @staticmethod
    def stepper_button(icon, end: str, on_clicked: Callable) -> Button:
        button = Button(
            name="settings-button-group-btn",
            style_classes=[end, "stepper-btn"],
            child=VariableIconLabel(icon_text=icon.symbol(), font_size=scaled_font(17)),
            on_clicked=on_clicked,
        )
        return add_hover_cursor(button)

    @staticmethod
    def group_button(
        child: Gtk.Widget, on_clicked: Callable, index: int, count: int
    ) -> Button:
        button = Button(
            name="settings-button-group-btn",
            child=Box(children=child),
            on_clicked=on_clicked,
        )
        if index == 0:
            button.add_style_class("first")
        if index == count - 1:
            button.add_style_class("last")
        return add_hover_cursor(button)

    @staticmethod
    def set_active(button: Button):
        for sibling in button.get_parent().get_children():
            sibling.remove_style_class("active")
        button.add_style_class("active")

    @staticmethod
    def framed_container(
        label: str, child, label_align: tuple = (0.1, 0.4)
    ) -> Gtk.Frame:
        frame = Gtk.Frame(label=label)
        frame.set_label_align(*label_align)
        frame.add(child)
        return frame

    @staticmethod
    def settings_list(bindings: Iterable, row_factory: Callable) -> ClippingBox:
        container = ClippingBox(
            style_classes="settings-list-container",
            orientation="v",
            spacing=scaled(3),
        )

        for binding in bindings:
            container.add(row_factory(binding))

        return container


class Stepper(Box):
    def __init__(
        self,
        min_val: int,
        max_val: int,
        step: int,
        callback: Callable,
        initial_val: int,
        unit: str = "",
    ):
        super().__init__(spacing=scaled(4), v_align="center")
        self.min_val, self.max_val = min_val, max_val
        self.callback = callback
        self.value = max(min_val, min(max_val, initial_val))

        self.entry = Entry(name="stepper-entry", text=str(self.value))
        self.entry.set_alignment(0.5)
        self.entry.set_max_length(len(str(max_val)))
        self.value_box = Box(
            name="stepper-value",
            children=Box(
                spacing=scaled(4),
                h_align="center",
                h_expand=True,
                children=[self.entry, Label(label=unit)],
            ),
        )
        self.entry.connect("changed", self._on_typing)
        self.entry.connect("activate", self._commit_typed)
        self.entry.connect("focus-out-event", self._commit_typed)

        self.minus = LayoutBuilder.stepper_button(
            icons.material.remove_material,
            "first",
            lambda *_: self.set_value(self.value - step),
        )
        self.plus = LayoutBuilder.stepper_button(
            icons.material.add_material,
            "last",
            lambda *_: self.set_value(self.value + step),
        )
        self.children = [self.minus, self.value_box, self.plus]
        self._update_sensitivity()
        self._fit_entry_to_text()

    def set_value(self, value: int):
        value = max(self.min_val, min(self.max_val, value))
        self.entry.set_text(str(value))
        if value == self.value:
            return
        self.value = value
        self._update_sensitivity()
        self.callback(value)

    def set_range(self, min_val: int, max_val: int):
        self.min_val, self.max_val = min_val, max_val
        self.entry.set_max_length(len(str(max_val)))
        self._update_sensitivity()

    def _commit_typed(self, *_):
        text = self.entry.get_text().strip()
        self.set_value(int(text) if text.isdigit() else self.value)
        return False

    def _on_typing(self, *_):
        text = self.entry.get_text().strip()
        is_valid = text.isdigit() and self.min_val <= int(text) <= self.max_val
        if is_valid or not text:
            self.value_box.remove_style_class("out-of-range")
        else:
            self.value_box.add_style_class("out-of-range")
        self._fit_entry_to_text()

    def _fit_entry_to_text(self):
        # in chars, so gtk sizes it with the final font
        self.entry.set_width_chars(max(1, len(self.entry.get_text())))

    def _update_sensitivity(self):
        self.minus.set_sensitive(self.value > self.min_val)
        self.plus.set_sensitive(self.value < self.max_val)


@dataclass
class TabConfig:
    id: str
    label: str
    icon: str
    widget_factory: Callable
    category: str = None
    _widget: Any = None

    @property
    def widget(self):
        if self._widget is None:
            self._widget = self.widget_factory()
        return self._widget


class SectionBuilderMixin:
    def build_section(
        self, title: str | None, bindings: Iterable, row_factory: Callable
    ) -> Box:
        section_box = Box(
            style_classes="settings-section-container",
            orientation="v",
            spacing=scaled(6),
        )

        if title:
            section_box.add(
                Label(
                    label=title,
                    style_classes="section-subheading",
                    h_align="start",
                )
            )

        if bindings:
            section_box.add(LayoutBuilder.settings_list(bindings, row_factory))

        return section_box
