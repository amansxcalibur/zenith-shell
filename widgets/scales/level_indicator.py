import math

from fabric.widgets.box import Box

from icons.icon import Icon

from services.animator import Animator

from utils.ui_scale import scaled, scaled_font

from widgets.graphs import rounded_rect, theme_color
from widgets.scales.track_decor import draw_icon, lay_out_icon

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk  # type: ignore


class LevelIndicator(Box):
    THICKNESS = scaled(32)
    VERTICAL_LENGTH = scaled(290)
    LINE_THICKNESS = scaled(3)
    ICON_SIZE = round(scaled_font(22))
    BOOST_COLOR = Gdk.RGBA(0.894, 0.325, 0.325, 1)  # as in styles/volume.css

    def __init__(self, max_level: float = 1.0, is_vertical: bool = False):
        self._max_level = max_level
        self._is_vertical = is_vertical
        self._icon: Icon | None = None
        self._is_muted = False

        self._bar = Gtk.DrawingArea(hexpand=not is_vertical)
        self._bar.set_size_request(
            self.THICKNESS, self.VERTICAL_LENGTH if is_vertical else self.THICKNESS
        )
        self._bar.connect("draw", self._draw)
        self._bar.show()
        self._animator = Animator(
            bezier_curve=(0.15, 0.88, 0.68, 0.95),
            duration=0.3,
            tick_widget=self._bar,
            notify_value=lambda *_: self._bar.queue_draw(),
        )
        super().__init__(
            name="level-indicator",
            h_align="center" if is_vertical else "fill",
            children=self._bar,
        )

    def set_level(self, level: float, icon: Icon, is_muted: bool = False) -> None:
        is_first = self._icon is None
        self._icon = icon
        self._is_muted = is_muted
        self._animator.pause()
        if is_first:
            self._animator.value = level
        else:
            self._animator.min_value = self._animator.value
            self._animator.max_value = level
            self._animator.play()
        self._bar.queue_draw()

    def _draw(self, bar: Gtk.DrawingArea, cr) -> bool:
        if self._icon is None:
            return False
        width, height = bar.get_allocated_width(), bar.get_allocated_height()
        length, thickness = (height, width) if self._is_vertical else (width, height)
        if self._is_vertical:
            # lay it on its side, so it fills from the bottom up
            cr.translate(0, height)
            cr.rotate(-math.pi / 2)

        def get_fill_length(share: float) -> float:
            return thickness + (length - thickness) * min(share, 1)

        level = max(self._animator.value, 0)
        filled = get_fill_length(level)
        icon_x = filled - thickness / 2
        Gdk.cairo_set_source_rgba(cr, theme_color(bar, "outline-variant"))
        line_y = (thickness - self.LINE_THICKNESS) / 2
        rounded_rect(
            cr,
            icon_x,
            line_y,
            length - thickness / 2 - icon_x,  # ends where the icon does at 100%
            self.LINE_THICKNESS,
            self.LINE_THICKNESS / 2,
        )
        cr.fill()

        Gdk.cairo_set_source_rgba(
            cr,
            theme_color(bar, "outline" if self._is_muted else "primary"),
        )
        rounded_rect(cr, 0, 0, filled, thickness, thickness / 2)
        cr.fill()

        if level > 1 and not self._is_muted:
            # the boost eats into the full bar from its end
            boosted = get_fill_length((level - 1) / (self._max_level - 1))
            Gdk.cairo_set_source_rgba(cr, self.BOOST_COLOR)
            rounded_rect(cr, length - boosted, 0, boosted, thickness, thickness / 2)
            cr.fill()

        cr.translate(icon_x, thickness / 2)
        if self._is_vertical:
            cr.rotate(math.pi / 2)
        layout, ink = lay_out_icon(cr, self._icon, self.ICON_SIZE)
        Gdk.cairo_set_source_rgba(cr, theme_color(bar, "background"))
        draw_icon(cr, layout, ink, 0, 0)
        return False
