from typing import ClassVar
from dataclasses import dataclass
from collections.abc import Callable

from fabric.widgets.box import Box
from fabric.widgets.label import Label
from fabric.widgets.stack import Stack
from fabric.widgets.button import Button

import icons

from utils.ui_scale import scaled, scaled_font
from utils.helpers import set_enabled

from widgets.scales.gapped_scale import cut_scale_gap
from widgets.scales.animated_scale import AnimatedScale
from widgets.variable_font_label import Font, VariableIconLabel, VariableFontLabel

from ..base import BaseWidget, LayoutBuilder

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib  # type: ignore

FONT_SAMPLE_SIZE = scaled_font(78)
PREVIEW_SPACING = scaled(8)


@dataclass(frozen=True)
class Axis:
    tag: str
    name: str
    min_val: float
    max_val: float
    default: float
    step: float = 1
    # the linked slider runs these the other way
    is_reversed: bool = False


ICON_AXES = (
    Axis("FILL", "Fill", 0, 1, 0, 0.1),
    Axis("wght", "Weight", 100, 700, 400, 50),
    Axis("GRAD", "Grade", -50, 200, 0, 25),
    Axis("opsz", "Optical size", 20, 48, 24, 4),
)

FONT_AXES = {
    Font.ROBOTO_FLEX: (
        Axis("wght", "Weight", 100, 1000, 400, 50),
        Axis("wdth", "Width", 25, 151, 100),
        Axis("opsz", "Optical size", 8, 144, 14, is_reversed=True),
        Axis("GRAD", "Grade", -200, 150, 0),
        Axis("slnt", "Slant", -10, 0, 0, is_reversed=True),
        Axis("XTRA", "Counter width", 323, 603, 468),
    ),
    Font.GOOGLE_SANS_FLEX: (
        Axis("wght", "Weight", 1, 1000, 400, 50),
        Axis("wdth", "Width", 25, 151, 100),
        Axis("opsz", "Optical size", 6, 144, 18, is_reversed=True),
        Axis("GRAD", "Grade", 0, 100, 0),
        Axis("slnt", "Slant", -10, 0, 0, is_reversed=True),
        Axis("ROND", "Roundness", 0, 100, 0),
    ),
}


class IconVariationsTab(BaseWidget):
    DEMO_ICONS: ClassVar = (
        icons.material.home,
        icons.material.search,
        icons.material.settings,
        icons.material.arrow_forward,
        icons.material.edit_material,
        icons.material.brightness_material,
    )
    PRESETS: ClassVar = {
        "Thin": {"FILL": 0, "wght": 100},
        "Regular": {"FILL": 0, "wght": 400},
        "Bold": {"FILL": 1, "wght": 700},
        "Graded": {"FILL": 1, "wght": 400, "GRAD": 200},
    }

    def _build_ui(self):
        self.icon = VariableIconLabel(
            icon_text=self.DEMO_ICONS[0].symbol(),
            font_size=scaled_font(88),
            v_expand=True,
        )
        labels = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)
        self.scales = {}
        axis_rows = []
        for axis in ICON_AXES:
            row, self.scales[axis.tag] = create_axis_row(axis, self._apply, labels)
            axis_rows.append(row)
        self._apply()

        presets = LayoutBuilder.row("Presets", self._create_presets())
        preview = create_preview(self.icon, self._create_icon_picker())
        self.container = Box(
            orientation="v",
            spacing=scaled(20),
            children=[
                preview,
                LayoutBuilder.settings_list([presets, *axis_rows], lambda row: row),
            ],
        )

    def _create_icon_picker(self) -> Box:
        picker = Box(spacing=scaled(4), h_align="center")
        for index, icon in enumerate(self.DEMO_ICONS):
            symbol = icon.symbol()
            button = LayoutBuilder.group_button(
                VariableIconLabel(icon_text=symbol, font_size=scaled_font(20)),
                lambda b, symbol=symbol: self._pick_icon(b, symbol),
                index,
                len(self.DEMO_ICONS),
            )
            if index == 0:
                button.add_style_class("active")
            picker.add(button)
        return picker

    def _pick_icon(self, button: Button, symbol: str):
        LayoutBuilder.set_active(button)
        self.icon.set_icon(symbol)

    def _create_presets(self) -> Box:
        group = Box(spacing=scaled(4), v_align="center")
        for index, (name, values) in enumerate(self.PRESETS.items()):
            group.add(
                LayoutBuilder.group_button(
                    Label(label=name),
                    lambda _b, values=values: self._apply_preset(values),
                    index,
                    len(self.PRESETS),
                )
            )
        return group

    def _apply_preset(self, values: dict):
        for axis in ICON_AXES:
            self.scales[axis.tag].animate_value(values.get(axis.tag, axis.default))

    def _apply(self):
        self.icon.set_variations(
            **{tag: scale.get_value() for tag, scale in self.scales.items()}
        )


class FontVariationsTab(BaseWidget):
    SAMPLE_TEXT = "WOW"

    def _build_ui(self):
        # only these two change with the font, the picker stays put
        self.samples = Stack(transition_type="crossfade", transition_duration=150)
        self.samples.set_hhomogeneous(False)
        self.axis_lists = Stack(transition_type="crossfade", transition_duration=150)
        self.fonts = {}
        for font in FONT_AXES:
            controls = FontAxisControls(font, self.SAMPLE_TEXT, self._get_sample_room)
            self.fonts[font] = controls
            self.samples.add_named(controls.sample, font)
            self.axis_lists.add_named(controls.axis_list, font)

        self.picker = self._create_font_picker()
        self.picker.set_valign(Gtk.Align.CENTER)
        preview = create_preview(self.samples, self.picker, orientation="h")
        self.container = Box(
            orientation="v", spacing=scaled(8), children=[preview, self.axis_lists]
        )
        self.container.connect(
            "size-allocate", lambda *_: GLib.idle_add(self._fit_visible_sample)
        )

    def _create_font_picker(self) -> Box:
        picker = Box(style_classes="vertical-group", orientation="v", spacing=scaled(4))
        for index, font in enumerate(FONT_AXES):
            button = LayoutBuilder.group_button(
                Label(label=font),
                lambda b, font=font: self._show_font(b, font),
                index,
                len(FONT_AXES),
            )
            if index == 0:
                button.add_style_class("active")
            picker.add(button)
        return picker

    def _show_font(self, button: Button, font: Font):
        LayoutBuilder.set_active(button)
        self.samples.set_visible_child_name(font)
        self.axis_lists.set_visible_child_name(font)

    def _get_sample_room(self) -> int:
        return (
            self.container.get_allocated_width()
            - self.picker.get_allocated_width()
            - PREVIEW_SPACING
        )

    def _fit_visible_sample(self) -> bool:
        self.fonts[self.samples.get_visible_child_name()].fit_sample()
        return False


class FontAxisControls:
    def __init__(self, font: Font, text: str, get_room: Callable[[], int]):
        self.axes = FONT_AXES[font]
        self.get_room = get_room
        self.sample_size = FONT_SAMPLE_SIZE
        self.is_height_held = False
        self.is_linked = False
        self.sample = VariableFontLabel(
            text, font_family=font, font_size=FONT_SAMPLE_SIZE, v_expand=True
        )
        labels = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)
        self.scales = {}
        axis_rows = []
        for axis in self.axes:
            row, self.scales[axis.tag] = create_axis_row(axis, self._apply, labels)
            axis_rows.append(row)
        self._apply()

        link_row = self._create_link_row(labels, axis_rows)
        self.axis_list = LayoutBuilder.settings_list(
            [link_row, *axis_rows], lambda row: row
        )

    def _create_link_row(self, labels: Gtk.SizeGroup, axis_rows: list) -> Box:
        self.master = AnimatedScale(
            name="control-slider-mui",
            style_classes=["variation-scale"],
            orientation="h",
            h_expand=True,
            increments=(1, 1),
            min_value=0,
            max_value=100,
            value=50,
        )
        self.master.set_round_digits(0)
        cut_scale_gap(self.master)
        self.master.connect("value-changed", lambda *_: self._apply_master())

        switch = Gtk.Switch(name="matugen-switcher", valign=Gtk.Align.CENTER)
        switch.connect(
            "notify::active", lambda s, _p: self._link(s.get_active(), axis_rows)
        )
        self._link(False, axis_rows)

        title = Label(label="Link axes", h_align="start")
        title.set_xalign(0)
        labels.add_widget(title)
        return Box(
            style_classes=["settings-item", "settings-row"],
            spacing=scaled(10),
            children=[title, self.master, switch],
        )

    def _link(self, is_linked: bool, axis_rows: list):
        self.is_linked = is_linked
        set_enabled(self.master, is_linked)
        for row in axis_rows:
            set_enabled(row, not is_linked)
        if is_linked:
            self._apply_master()

    def _apply_master(self):
        if not self.is_linked:
            return
        share = self.master.get_value() / 100
        for axis in self.axes:
            position = 1 - share if axis.is_reversed else share
            value = axis.min_val + position * (axis.max_val - axis.min_val)
            self.scales[axis.tag].set_value(value)

    def _apply(self):
        self.sample.set_variations(
            **{tag: int(scale.get_value()) for tag, scale in self.scales.items()}
        )
        self.fit_sample()

    def fit_sample(self):
        if not self.sample.get_mapped():
            return
        # wide axes would push the page wider, so shrink to the room left
        room = self.get_room()
        width, _ = self.sample.get_layout().get_pixel_size()
        if room <= 0 or not width:
            return
        if not self.is_height_held:
            # a shrunk sample would pull the rows up mid-drag
            self.sample.set_size_request(-1, self.sample.get_allocated_height())
            self.is_height_held = True
        fitted = min(FONT_SAMPLE_SIZE, int(self.sample_size * room / width))
        if fitted != self.sample_size:
            self.sample_size = fitted
            self.sample.set_font_size(fitted)


def create_preview(
    sample: Gtk.Widget, picker: Gtk.Widget, orientation: str = "v"
) -> Box:
    sample.set_hexpand(True)
    return Box(
        orientation=orientation,
        spacing=PREVIEW_SPACING,
        children=[sample, picker],
    )


def create_axis_row(
    axis: Axis, on_changed: Callable, labels: Gtk.SizeGroup
) -> tuple[Box, AnimatedScale]:
    is_fractional = axis.step < 1
    title = Label(label=axis.name, h_align="start")
    title.set_xalign(0)
    labels.add_widget(title)
    value_label = Label(style_classes="slider-value-label")
    value_label.set_xalign(1)
    value_label.set_width_chars(4)

    scale = AnimatedScale(
        name="control-slider-mui",
        style_classes=["variation-scale"],
        orientation="h",
        h_expand=True,
        increments=(axis.step, axis.step),
        min_value=axis.min_val,
        max_value=axis.max_val,
        value=axis.default,
    )
    scale.set_round_digits(1 if is_fractional else 0)
    cut_scale_gap(scale)

    def show_value(*_):
        value = scale.get_value()
        value_label.set_label(f"{value:.1f}" if is_fractional else f"{round(value)}")

    def on_value_changed(*_):
        show_value()
        on_changed()

    scale.connect("value-changed", on_value_changed)
    show_value()

    text = Box(
        orientation="v",
        v_align="center",
        children=[
            title,
            Label(label=axis.tag, style_classes="module-hint", h_align="start"),
        ],
    )
    row = Box(
        style_classes=["settings-item", "settings-row"],
        spacing=scaled(10),
        children=[text, scale, value_label],
    )
    return row, scale
