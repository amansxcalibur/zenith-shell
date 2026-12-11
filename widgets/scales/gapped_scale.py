import math
import cairo
from collections.abc import Iterable

from utils.ui_scale import scaled

from widgets.graphs import rounded_rect, theme_color

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GObject, Gtk  # type: ignore


HANDLE_WIDTH = scaled(4)  # as in the stylesheets
HANDLE_GAP = scaled(6)
INSIDE_RADIUS = scaled(2)
STOP_RADIUS = scaled(2)


def cut_scale_gap(scale: Gtk.Scale, gap: float = HANDLE_GAP) -> None:
    metrics: dict = {}  # css lookups per state cache
    scale.connect("style-updated", lambda *_: metrics.clear())
    scale.connect("draw", _begin)
    scale.connect_after("draw", _cut, gap, metrics)
    # gtk only repaints the handle's box, not our gap, and the handle only
    # moves on allocate (the pill's offscreen can paint before that)
    scale.connect("size-allocate", lambda s, _a: s.queue_draw())


def _node(scale: Gtk.Scale, *names: str, state=Gtk.StateFlags.NORMAL):
    path = scale.get_path().copy()
    path.iter_set_state(-1, scale.get_state_flags())
    for name in names:
        path.append_type(GObject.TYPE_NONE)
        path.iter_set_object_name(-1, name)
    path.iter_set_state(-1, state)
    context = Gtk.StyleContext()
    context.set_path(path)
    context.set_parent(scale.get_style_context())
    return context


def _begin(_scale, cr) -> bool:
    cr.push_group()
    return False


def _measure(scale: Gtk.Scale, vertical: bool, held: Gtk.StateFlags):
    slider = _node(scale, "contents", "trough", "slider", state=held)
    trough = _node(scale, "contents", "trough")
    m = slider.get_margin(held)
    # trough stretches to fit the handle
    size = "min-width" if vertical else "min-height"
    side = (m.left + m.right) if vertical else (m.top + m.bottom)
    thickness = max(
        trough.get_property(size, 0), slider.get_property(size, held) + side
    )
    margins = (m.top, m.bottom) if vertical else (m.left, m.right)
    return *margins, thickness


def _cut(scale: Gtk.Scale, cr, gap: float, metrics: dict) -> bool:
    vertical = scale.get_orientation() == Gtk.Orientation.VERTICAL
    held = (
        Gtk.StateFlags.ACTIVE
        if Gtk.grab_get_current() == scale
        else Gtk.StateFlags.NORMAL
    )
    key = (scale.get_state_flags(), held)
    if key not in metrics:
        metrics[key] = _measure(scale, vertical, held)
    lo_margin, hi_margin, thickness = metrics[key]

    start, end = scale.get_slider_range()
    lo, hi = start + lo_margin, end - hi_margin  # the drawn handle
    rect = scale.get_range_rect()
    across = rect.width if vertical else rect.height
    centre = (rect.x if vertical else rect.y) + across / 2
    band = (centre - thickness / 2, thickness)

    # corners shrink near the edges so short stubs go flat
    first, last = (
        (rect.y, rect.y + rect.height) if vertical else (rect.x, rect.x + rect.width)
    )
    before, after = lo - gap, hi + gap
    r_before = max(0, min(INSIDE_RADIUS, (before - first) / 2))
    r_after = max(0, min(INSIDE_RADIUS, (last - after) / 2))
    ends = (
        (before - 2 * r_before, before, r_before),
        (after, after + 2 * r_after, r_after),
    )
    cut_from, cut_to = before - r_before, after + r_after

    def box(a, b, c0, c1):
        return (c0, a, c1, b - a) if vertical else (a, c0, b - a, c1)

    cr.save()
    cr.rectangle(*box(cut_from, cut_to, rect.x if vertical else rect.y, across))
    cr.clip_preserve()
    # keep the handle and the rounded track ends
    cr.rectangle(*box(lo, hi, rect.x if vertical else rect.y, across))
    for a, b, r in ends:
        if r > 0:
            rounded_rect(cr, *box(a, b, *band), r)
    cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
    cr.set_operator(cairo.OPERATOR_DEST_OUT)
    cr.set_source_rgba(0, 0, 0, 1)
    cr.fill()
    cr.restore()
    cr.pop_group_to_source()
    cr.paint()
    return False


def add_scale_stops(
    scale: Gtk.Scale, stops: Iterable[float], default: float | None = None
) -> None:
    scale.connect_after("draw", _draw_stops, tuple(stops), default)


def _draw_stops(scale: Gtk.Scale, cr, stops, default: float | None) -> bool:
    track = scale.get_range_rect()
    handle = get_handle_position(scale, scale.get_value())
    for stop in stops:
        x = get_handle_position(scale, stop)
        if abs(x - handle) < HANDLE_WIDTH / 2 + HANDLE_GAP + STOP_RADIUS:
            continue  # in the gap
        color = theme_color(scale, "on-primary" if x < handle else "on-surface-variant")
        # a marked default stands out from the other stops
        if default is not None and stop != default:
            color.alpha = 0.5
        Gdk.cairo_set_source_rgba(cr, color)
        cr.arc(x, track.y + track.height / 2, STOP_RADIUS, 0, math.tau)
        cr.fill()
    return False


def get_handle_position(scale: Gtk.Scale, value: float) -> float:
    track = scale.get_range_rect()
    start, end = scale.get_slider_range()
    adjustment = scale.get_adjustment()
    low, high = adjustment.get_lower(), adjustment.get_upper()
    offset = (value - scale.get_value()) / (high - low) if high > low else 0
    if scale.get_inverted():
        offset = -offset
    # the stylesheet's margin makes the slider's box longer than its handle
    margin = end - start - HANDLE_WIDTH
    if scale.get_orientation() == Gtk.Orientation.VERTICAL:
        return start + HANDLE_WIDTH / 2 + offset * (track.height - margin)
    return end - HANDLE_WIDTH / 2 + offset * (track.width - margin)
