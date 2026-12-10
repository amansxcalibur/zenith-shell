import math
from collections.abc import Callable, Sequence

from fabric.widgets.box import Box
from fabric.widgets.label import Label

from utils.scale import scaled

from widgets.graphs import theme_color
from widgets.animated_scale import AnimatedScale
from widgets.gapped_slider import cut_slider_gap

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk  # type: ignore

HANDLE_WIDTH = scaled(4)  # as in styles/controls.css
STOP_RADIUS = scaled(2)


class StepSlider(Box):
    def __init__(
        self,
        title: str,
        steps: Sequence[float],
        value: float,
        on_picked: Callable[[float], None],
        default: float | None = None,
        format_value: Callable[[float], str] = str,
    ):
        self._steps = steps
        self._value = value
        self._on_picked = on_picked
        self._default = default
        self._format_value = format_value

        name_label = Label(label=title, h_align="start", h_expand=True)
        self._value_label = Label(
            label=format_value(value), style_classes="slider-value-label"
        )
        self._value_label.set_xalign(1)
        self._slider = AnimatedScale(
            name="slider-mui",
            style_classes="step-slider",
            orientation="h",
            h_expand=True,
            increments=(1, 1),
            # over the steps' indexes, they may be unevenly spaced
            min_value=0,
            max_value=len(steps) - 1,
            value=steps.index(value),
        )
        self._slider.set_round_digits(0)  # whole steps while dragging
        cut_slider_gap(self._slider, radius=scaled(5))
        self._slider.connect("value-changed", self._on_value_changed)
        self._slider.connect_after("draw", self._draw_stops)

        super().__init__(
            orientation="v",
            spacing=scaled(4),
            h_expand=True,
            children=[Box(children=[name_label, self._value_label]), self._slider],
        )

    def _on_value_changed(self, slider: Gtk.Scale):
        value = self._steps[round(slider.get_value())]
        if value == self._value:
            return
        self._value = value
        self._value_label.set_label(self._format_value(value))
        self._on_picked(value)

    def _draw_stops(self, slider: Gtk.Scale, cr) -> bool:
        empty_color = slider.get_style_context().get_color(slider.get_state_flags())
        current = round(slider.get_value())
        start, end = slider.get_slider_range()
        track = slider.get_range_rect()
        margin = end - start - HANDLE_WIDTH
        stop_gap = (track.width - margin) / (len(self._steps) - 1)
        for index, step in enumerate(self._steps):
            if index == current:
                continue  # the handle is on it
            is_filled = index < current
            color = theme_color(slider, "on-primary") if is_filled else empty_color
            color.alpha = 1 if step == self._default else 0.5
            Gdk.cairo_set_source_rgba(cr, color)
            x = end - HANDLE_WIDTH / 2 + (index - current) * stop_gap
            cr.arc(x, track.y + track.height / 2, STOP_RADIUS, 0, math.tau)
            cr.fill()
        return False
