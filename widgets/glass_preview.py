import math
import cairo
import colorsys

from expressive_shapes.geometry.rounded_polygon import RoundedPolygon
from expressive_shapes.shapes.shape_presets import flower

from utils.ui_scale import scaled

from widgets.graphs import rounded_rect, theme_color

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk  # type: ignore

BLUR_HALVINGS = 4
EDGE_ALPHA = 0.35
HIGHLIGHT_ALPHA = 0.6
TINT_ALPHA = 0.18
SHINE_ALPHA = 0.2
SATURATION_BOOST = 1.8
CARD_RADIUS = scaled(16)
PANE_INSET = 0.14
SHAPE_CENTER = (0.3, 0.78)
SHAPE_SCALE = 0.95
SHAPE_TILT = 15


def get_shape_polygon(unit_data) -> RoundedPolygon:
    vertices = [coord for (point, _) in unit_data for coord in point]
    rounding = [rounding for (_, rounding) in unit_data]
    return RoundedPolygon.create(vertices=vertices, per_vertex_rounding=rounding)


def trace_polygon(cr, polygon: RoundedPolygon) -> None:
    curves = polygon.get_all_curves()
    cr.move_to(curves[0].p0.x, curves[0].p0.y)
    for c in curves:
        cr.curve_to(c.p1.x, c.p1.y, c.p2.x, c.p2.y, c.p3.x, c.p3.y)
    cr.close_path()


def blur(surface: cairo.ImageSurface) -> cairo.ImageSurface:
    # halve then grow back with bilinear filtering, a cheap stand-in for a gaussian
    levels = [surface]
    for _ in range(BLUR_HALVINGS):
        prev = levels[-1]
        w, h = max(1, prev.get_width() // 2), max(1, prev.get_height() // 2)
        levels.append(resample(prev, w, h))
    result = levels[-1]
    for level in reversed(levels[:-1]):
        result = resample(result, level.get_width(), level.get_height())
    return result


def resample(src: cairo.ImageSurface, width: int, height: int) -> cairo.ImageSurface:
    dst = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    cr = cairo.Context(dst)
    cr.scale(width / src.get_width(), height / src.get_height())
    cr.set_source_surface(src, 0, 0)
    pattern = cr.get_source()
    pattern.set_filter(cairo.FILTER_GOOD)
    pattern.set_extend(cairo.EXTEND_PAD)
    cr.paint()
    return dst


def draw_backdrop(cr, side: float, polygon: RoundedPolygon, card, shape) -> None:
    rounded_rect(cr, 0, 0, side, side, CARD_RADIUS)
    Gdk.cairo_set_source_rgba(cr, card)
    cr.fill_preserve()
    cr.save()
    cr.clip()
    cr.translate(SHAPE_CENTER[0] * side, SHAPE_CENTER[1] * side)
    cr.rotate(math.radians(SHAPE_TILT))
    cr.scale(SHAPE_SCALE * side, SHAPE_SCALE * side)
    cr.translate(-0.5, -0.5)
    trace_polygon(cr, polygon)
    Gdk.cairo_set_source_rgba(cr, shape)
    cr.fill()
    cr.restore()


def get_pane(side: float) -> tuple[float, float, float, float, float]:
    inset = PANE_INSET * side
    pane_side = side - 2 * inset
    # a scaled down copy of the card, since the inset is wider than its corners
    radius = CARD_RADIUS * pane_side / side
    return inset, inset, pane_side, pane_side, radius


def saturate(color: Gdk.RGBA) -> Gdk.RGBA:
    h, s, v = colorsys.rgb_to_hsv(color.red, color.green, color.blue)
    r, g, b = colorsys.hsv_to_rgb(h, min(1.0, s * SATURATION_BOOST), v)
    return Gdk.RGBA(r, g, b, color.alpha)


def draw_glass_pane(
    cr, pane, blurred: cairo.ImageSurface, tint, shine, tint_alpha: float = TINT_ALPHA
) -> None:
    cr.save()
    rounded_rect(cr, *pane)
    cr.clip()
    cr.set_source_surface(blurred, 0, 0)
    cr.paint()
    cr.set_source_rgba(tint.red, tint.green, tint.blue, tint_alpha)
    cr.paint()
    cr.set_source_rgba(shine.red, shine.green, shine.blue, SHINE_ALPHA)
    cr.paint()
    cr.restore()

    x, y, w, h, r = pane
    rounded_rect(cr, x + 0.5, y + 0.5, w - 1, h - 1, r - 0.5)
    cr.set_source_rgba(shine.red, shine.green, shine.blue, EDGE_ALPHA)
    cr.set_line_width(1)
    cr.stroke()
    draw_top_highlight(cr, pane, shine)


# the shell's inset 0 1px 0 0 --glass-highlight
def draw_top_highlight(cr, pane, shine) -> None:
    x, y, w, h, r = pane
    cr.save()
    rounded_rect(cr, *pane)
    cr.clip()
    rounded_rect(cr, *pane)
    rounded_rect(cr, x, y + 1, w, h, r)
    cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
    cr.set_source_rgba(shine.red, shine.green, shine.blue, HIGHLIGHT_ALPHA)
    cr.fill()
    cr.restore()


def draw_opaque_pane(cr, pane, fill) -> None:
    rounded_rect(cr, *pane)
    Gdk.cairo_set_source_rgba(cr, fill)
    cr.fill()


class GlassPreview(Gtk.DrawingArea):
    def __init__(self, is_glass: bool, size: int = scaled(150), shape=flower):
        super().__init__()
        self.is_glass = is_glass
        self.set_size_request(size, size)
        self._polygon = get_shape_polygon(shape)
        self._cached_key = None
        self._backdrop = None
        self._blurred_backdrop = None
        self.connect("draw", self._on_draw)
        self.connect("style-updated", lambda *_: self.queue_draw())

    def _on_draw(self, _widget, cr) -> bool:
        width, height = self.get_allocated_width(), self.get_allocated_height()
        side = min(width, height)
        if side <= 0:
            return False
        cr.translate((width - side) / 2, (height - side) / 2)

        self._ensure_backdrop(side)
        cr.set_source_surface(self._backdrop, 0, 0)
        cr.paint()

        pane = get_pane(side)
        if self.is_glass:
            draw_glass_pane(
                cr,
                pane,
                self._blurred_backdrop,
                theme_color(self, "glass-tint"),
                theme_color(self, "glass-shine"),
            )
        else:
            draw_opaque_pane(cr, pane, theme_color(self, "surface"))
        return False

    def _ensure_backdrop(self, side: int) -> None:
        scale = self.get_scale_factor()
        card = saturate(theme_color(self, "primary-fixed-dim"))
        shape = saturate(theme_color(self, "tertiary-fixed-dim"))
        key = (side, scale, card.to_string(), shape.to_string())
        if key == self._cached_key:
            return

        pixels = side * scale
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, pixels, pixels)
        cr = cairo.Context(surface)
        cr.scale(scale, scale)
        draw_backdrop(cr, side, self._polygon, card, shape)

        self._backdrop = surface
        self._blurred_backdrop = blur(surface) if self.is_glass else None
        for s in filter(None, (self._backdrop, self._blurred_backdrop)):
            s.set_device_scale(scale, scale)
        self._cached_key = key
