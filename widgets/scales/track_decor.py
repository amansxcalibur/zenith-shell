import math
import cairo
from collections.abc import Callable, Iterable

from fabric.widgets.scale import Scale

from icons.icon import Icon

from utils.ui_scale import scaled, scaled_font

from widgets.scales.gapped_scale import HANDLE_GAP, HANDLE_WIDTH, get_handle_position

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, Gtk, Pango, PangoCairo  # type: ignore

ICON_FAMILY = "Material Symbols Rounded"

# all px
ICON_SIZE = round(scaled_font(27))
ICON_INSET = scaled(16)  # centred in the track's round end
ICON_GAP = scaled(6)  # to the handle's gap, once the icon jumps over it
VALUE_SIZE = round(scaled_font(12))
STOP_SIZE = scaled(4)
HANDLE_CLEARANCE = HANDLE_WIDTH / 2 + HANDLE_GAP
BUBBLE_HEIGHT = scaled(22)
BUBBLE_PADDING = scaled(6)
BUBBLE_GAP = scaled(12)  # to the handle, so its gap shows
BUBBLE_MARGIN = scaled(4)  # to the track end and the icon


def _font(family: str | None, px: int, bold: bool = False, filled: bool = False):
    desc = Pango.FontDescription()
    if family:
        desc.set_family(family)
    desc.set_absolute_size(px * Pango.SCALE)
    if bold:
        desc.set_weight(Pango.Weight.BOLD)
    if filled:
        desc.set_variations("FILL=1")
    return desc


def _lay_out(cr, text: str, desc):
    layout = PangoCairo.create_layout(cr)
    layout.set_font_description(desc)
    layout.set_text(text, -1)
    return layout


def lay_out_icon(cr, icon: Icon, size: int, is_filled: bool = False):
    layout = _lay_out(cr, icon.symbol(), _font(ICON_FAMILY, size, filled=is_filled))
    ink, _ = layout.get_pixel_extents()
    return layout, ink


def draw_icon(cr, layout, ink, x: float, y: float) -> None:
    cr.move_to(x - ink.width / 2 - ink.x, y - ink.height / 2 - ink.y)
    PangoCairo.show_layout(cr, layout)


class TrackDecor:
    def __init__(
        self,
        scale: Scale,
        icon: Callable[[], Icon],
        value_text: Callable[[], str] | None = None,
        stops: Iterable[float] = (),
        is_icon_filled: bool = True,
        is_icon_on_fill: bool = False,
    ):
        self.scale = scale
        self.icon = icon
        self.value_text = value_text or (lambda: str(round(scale.get_value() * 100)))
        self.stops = tuple(stops)
        self.is_icon_filled = is_icon_filled
        self.is_icon_on_fill = is_icon_on_fill
        self.dragging = False
        self.hovered = False

        scale.connect_after("draw", self._draw)
        scale.connect("button-press-event", self._on_press, True)
        scale.connect("button-release-event", self._on_press, False)
        scale.connect("enter-notify-event", self._on_hover, True)
        scale.connect("leave-notify-event", self._on_hover, False)

    def refresh(self) -> None:
        self.scale.queue_draw()

    def _on_press(self, _widget, event, pressed: bool) -> bool:
        if event.button == 1:
            self.dragging = pressed
            self.scale.queue_draw()
        return False

    def _on_hover(self, _widget, event, hovered: bool) -> bool:
        if event.detail != Gdk.NotifyType.INFERIOR:
            self.hovered = hovered
            self.scale.queue_draw()
        return False

    def _covered(self, position: float) -> bool:
        # the fill runs from the handle to the bottom of an inverted track
        handle = get_handle_position(self.scale, self.scale.get_value())
        return position > handle if self.scale.get_inverted() else position < handle

    def _color(self, *classes: str, prop: str = "color") -> Gdk.RGBA:
        context = self.scale.get_style_context()
        context.save()
        for name in classes:
            context.add_class(name)
        state = context.get_state()
        color = (
            context.get_color(state)
            if prop == "color"
            else context.get_property(prop, state)
        )
        context.restore()
        return color

    def _ink(self, position: float) -> Gdk.RGBA:
        return self._color("on-fill") if self._covered(position) else self._color()

    def _value_font(self):
        context = self.scale.get_style_context()
        family = context.get_property("font", context.get_state()).get_family()
        return _font(family, VALUE_SIZE, bold=True)

    def _draw(self, _widget, cr: cairo.Context) -> bool:
        track = self.scale.get_range_rect()
        if track.width <= 0 or track.height <= 0:
            return False
        is_vertical = self.scale.get_orientation() == Gtk.Orientation.VERTICAL
        centre = (
            track.x + track.width / 2 if is_vertical else track.y + track.height / 2
        )
        handle = get_handle_position(self.scale, self.scale.get_value())

        def to_point(position: float) -> tuple[float, float]:
            return (centre, position) if is_vertical else (position, centre)

        for stop in self.stops:
            position = get_handle_position(self.scale, stop)
            if abs(position - handle) > HANDLE_CLEARANCE + STOP_SIZE / 2:
                Gdk.cairo_set_source_rgba(cr, self._ink(position))
                cr.arc(*to_point(position), STOP_SIZE / 2, 0, 2 * math.pi)
                cr.fill()

        layout, ink = lay_out_icon(cr, self.icon(), ICON_SIZE, self.is_icon_filled)
        reach = (ink.height if is_vertical else ink.width) / 2
        position = self._place_icon(track, is_vertical, handle, reach)
        x, y = to_point(position)
        Gdk.cairo_set_source_rgba(cr, self._ink(position))
        draw_icon(cr, layout, ink, x, y)

        if is_vertical and (self.dragging or self.hovered):
            handle_start, handle_end = self.scale.get_slider_range()
            # where the space past the handle starts
            below = position + reach if self._covered(position) else handle_end
            ceiling = track.y + BUBBLE_MARGIN
            if position < handle_start:  # the icon's above the handle
                ceiling = max(ceiling, position + reach + BUBBLE_MARGIN)
            self._draw_bubble(cr, centre, handle_start, below, ceiling, track.width)
        return False

    def _place_icon(self, track, is_vertical: bool, handle: float, reach: float):
        start, length = (
            (track.y, track.height) if is_vertical else (track.x, track.width)
        )
        is_at_start = self.scale.get_inverted() != self.is_icon_on_fill
        to_end, end = (-1, start) if is_at_start else (1, start + length)
        position = end - to_end * ICON_INSET
        if (position - handle) * to_end < HANDLE_CLEARANCE + reach:
            # handle's in the way, hop over it
            position = handle - to_end * (HANDLE_CLEARANCE + ICON_GAP + reach)
        return position

    def _draw_bubble(self, cr, centre, handle_start, below, ceiling, max_width):
        layout = _lay_out(cr, self.value_text(), self._value_font())
        ink, extents = layout.get_pixel_extents()
        # capped, three digits would spill past the track
        width = min(max(extents.width + 2 * BUBBLE_PADDING, BUBBLE_HEIGHT), max_width)
        # above the handle, or below it when there's no room
        top = handle_start - BUBBLE_GAP - BUBBLE_HEIGHT
        if top < ceiling:
            top = below + BUBBLE_GAP
        left = centre - width / 2

        radius = BUBBLE_HEIGHT / 2
        cr.new_sub_path()
        cr.arc(left + width - radius, top + radius, radius, -math.pi / 2, math.pi / 2)
        cr.arc(left + radius, top + radius, radius, math.pi / 2, 3 * math.pi / 2)
        cr.close_path()
        Gdk.cairo_set_source_rgba(cr, self._color("bubble", prop="background-color"))
        cr.fill()

        Gdk.cairo_set_source_rgba(cr, self._color("bubble"))
        # centred on the digits' ink, on whole pixels, or the top row blurs
        cr.move_to(
            round(centre - ink.width / 2) - ink.x,
            round(top + (BUBBLE_HEIGHT - ink.height) / 2) - ink.y,
        )
        PangoCairo.show_layout(cr, layout)
