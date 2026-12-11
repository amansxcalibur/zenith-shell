import math
import cairo

from expressive_shapes.geometry.rounded_polygon import RoundedPolygon
from expressive_shapes.shapes.shape_presets import flower, ghost_ish

import icons

from svg.weather import dark as weather_dark
from svg.weather import light as weather_light

from modules.core.bottom.dock.placement import (
    COMPACT_MODULE_SIDE_PADDING,
    COMPACT_PADDING,
    MODULE_RADIUS,
    MODULE_SIZE,
    PILL_RADIUS,
    edge_band,
)
from modules.core.bottom.dock.surface import Hole, trace_inner_edge, trace_silhouette

from services.animator import Animator, CubicBezierCurves

from utils.ui_scale import UI_SCALE, FONT_SCALE, scaled

from widgets.variable_font_label import Font
from widgets.graphs import rounded_rect, theme_color
from widgets.glass_preview import (
    blur,
    draw_glass_pane,
    draw_opaque_pane,
    get_shape_polygon,
    saturate,
    trace_polygon,
)

from .state import state

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Rsvg", "2.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, Gtk, Pango, PangoCairo, Rsvg  # type: ignore

PREVIEW_HEIGHT = scaled(240)
FRAME_RADIUS = scaled(28)
FLOWER_SIZE = scaled(340)
FLOWER_CENTER = (0.8, 0.26)
FLOWER_TURN = math.radians(90)  # per 100% of scale
GLIDE_SECONDS = 0.35
GLASS_TINT_ALPHA = 0.65  # enough to read the text
HOLE_CENTER = 0.45

WEATHER_PADDING = scaled(7)
WEATHER_GAP = scaled(2)
SUN_SIZE = scaled(20)
WORKSPACES = 10
WORKSPACE_PITCH = scaled(26)
WORKSPACE_DOT_RADIUS = scaled(4)
ACTIVE_WORKSPACE = scaled(32)
WORKSPACES_WIDTH = MODULE_SIZE + (WORKSPACES - 1) * WORKSPACE_PITCH
PILL_PADDING = scaled(14)
PLAYER_GAP = scaled(10)
PLAY_WIDTH = scaled(44)
PLAY_HEIGHT = scaled(34)
SEEK_BAR_STROKE = scaled(2.5)
HANDLE_HEIGHT = scaled(16)
WAVELENGTH = scaled(22)
WAVE_HEIGHT = scaled(2)


class ScalePreview(Gtk.DrawingArea):
    def __init__(self, is_glass: bool):
        super().__init__(name="scale-preview")
        self.set_size_request(-1, PREVIEW_HEIGHT)
        self.is_glass = is_glass
        self._shown = self._start = self._target = (UI_SCALE, FONT_SCALE)
        self._flower = get_shape_polygon(flower)
        self._ghost = get_shape_polygon(ghost_ish)
        self._light_sun, self._dark_sun = (
            Rsvg.Handle.new_from_data(weather.mostly_sunny.encode())
            for weather in (weather_light, weather_dark)
        )
        self._animator = Animator(
            bezier_curve=CubicBezierCurves.EMPHASIS,
            duration=GLIDE_SECONDS,
            tick_widget=self,
            notify_value=lambda animator, *_: self._glide(animator.value),
        )
        self.connect("style-updated", lambda *_: self.queue_draw())

    def set_glass(self, is_glass: bool):
        self.is_glass = is_glass
        self.queue_draw()

    def set_ui_scale(self, scale: float):
        self._glide_to((scale, self._target[1]))

    def set_font_scale(self, scale: float):
        self._glide_to((self._target[0], scale))

    def _glide_to(self, target: tuple[float, float]):
        if target == self._target:
            return
        self._animator.pause()
        self._start, self._target = self._shown, target
        self._animator.play()

    def _glide(self, progress: float):
        self._shown = tuple(
            start + (target - start) * progress
            for start, target in zip(self._start, self._target)
        )
        self.queue_draw()

    def do_draw(self, cr: cairo.Context) -> bool:
        width, height = self.get_allocated_width(), self.get_allocated_height()
        scale = self.get_scale_factor()
        backdrop = self._render_backdrop(width, height, scale)
        blurred = blur(backdrop) if self.is_glass else None
        for surface in filter(None, (backdrop, blurred)):
            surface.set_device_scale(scale, scale)

        cr.push_group()  # clipping each layer would leave a fringe on the corners
        cr.set_source_surface(backdrop, 0, 0)
        cr.paint()
        self._draw_dock(cr, width, height, blurred)
        cr.pop_group_to_source()
        rounded_rect(cr, 0, 0, width, height, FRAME_RADIUS)
        cr.fill()
        return False

    def _render_backdrop(
        self, width: int, height: int, scale: int
    ) -> cairo.ImageSurface:
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width * scale, height * scale)
        cr = cairo.Context(surface)
        cr.scale(scale, scale)
        Gdk.cairo_set_source_rgba(cr, saturate(theme_color(self, "primary-fixed-dim")))
        cr.paint()
        x, y = FLOWER_CENTER
        cr.translate(x * width, y * height)
        cr.rotate(self._shown[0] * FLOWER_TURN)
        trace_centered(cr, self._flower, FLOWER_SIZE)
        Gdk.cairo_set_source_rgba(cr, saturate(theme_color(self, "tertiary-fixed-dim")))
        cr.fill()
        return surface

    def _draw_dock(
        self, cr, width: int, height: int, blurred: cairo.ImageSurface | None
    ):
        zoom = self._get_zoom()
        padding = state.get(["bar", "PADDING"])
        gap = scaled(padding)
        side_gap = COMPACT_MODULE_SIDE_PADDING if padding == COMPACT_PADDING else gap
        band = edge_band(padding)
        depth = MODULE_SIZE + 2 * gap
        thickness = depth + band
        length = width / zoom

        pill_width, pill_height = self._measure_pill(self._shown[1])
        pill_x = length * HOLE_CENTER - pill_width / 2
        hole = Hole(
            start=pill_x - gap,
            size=pill_width + 2 * gap,
            depth=depth,
            flare=MODULE_RADIUS + gap,
            radius=PILL_RADIUS + gap,
        )

        dock_top = height - thickness * zoom
        cr.save()
        cr.translate(0, dock_top)
        cr.scale(zoom, zoom)
        if blurred or state.get(["bar", "BORDER"]):
            trace_inner_edge(cr, length, [hole])
            self._set_color(cr, "outline-variant")
            cr.set_line_width(scaled(2))  # the dock covers the inner half
            cr.stroke()
        trace_silhouette(cr, length, thickness, [hole])
        cr.restore()  # the path keeps its device coordinates
        self._fill_dock(cr, blurred)

        cr.save()
        cr.translate(0, dock_top)
        cr.scale(zoom, zoom)
        # the workspaces run off the frame, like a crop of a longer dock
        self._draw_workspaces(cr, hole.start - side_gap - WORKSPACES_WIDTH, gap)
        self._draw_weather(cr, hole.end + side_gap, gap)
        cr.restore()

        pill_bottom = height - (band + gap) * zoom
        pill = (
            pill_x * zoom,
            pill_bottom - pill_height * zoom,
            pill_width * zoom,
            pill_height * zoom,
            PILL_RADIUS * zoom,
        )
        self._draw_pill(cr, pill, blurred)
        if self._is_shrinking():
            self._draw_current_outline(cr, pill, dock_top)

    def _fill_dock(self, cr, blurred: cairo.ImageSurface | None):
        cr.save()
        cr.clip()
        if blurred:
            cr.set_source_surface(blurred, 0, 0)
            cr.paint()
            self._set_color(cr, "glass-tint", GLASS_TINT_ALPHA)
        else:
            self._set_color(cr, "shadow")
        cr.paint()
        cr.restore()

    def _draw_workspaces(self, cr, x: float, y: float):
        self._draw_module(cr, x, y, WORKSPACES_WIDTH)
        middle = y + MODULE_SIZE / 2
        center = x + MODULE_SIZE / 2
        if is_light_mode():
            self._set_color(cr, "on-surface-variant", 0.8)
        else:
            self._set_color(cr, "background")
        for _ in range(WORKSPACES - 1):
            cr.arc(center, middle, WORKSPACE_DOT_RADIUS, 0, math.tau)
            cr.fill()
            center += WORKSPACE_PITCH

        cr.save()
        cr.translate(center, middle)
        trace_centered(cr, self._ghost, ACTIVE_WORKSPACE)
        self._set_color(cr, "primary")
        cr.fill()
        cr.restore()

    def _draw_weather(self, cr, x: float, y: float):
        degrees = self._text("24°", 20, self._shown[1], wght=500)
        text_x = WEATHER_PADDING + SUN_SIZE + WEATHER_GAP
        width = text_x + get_size(degrees)[0] + WEATHER_PADDING
        self._draw_module(cr, x, y, width)

        sun = Rsvg.Rectangle()
        sun.x, sun.y = x + WEATHER_PADDING, y + (MODULE_SIZE - SUN_SIZE) / 2
        sun.width = sun.height = SUN_SIZE
        handle = self._light_sun if is_light_mode() else self._dark_sun
        handle.render_document(cr, sun)
        self._draw_text(cr, degrees, x + text_x, y + MODULE_SIZE / 2, "foreground")

    def _draw_module(self, cr, x: float, y: float, width: float):
        color = "glass-shine" if self.is_glass else "surface-bright"
        self._fill_rect(cr, (x, y, width, MODULE_SIZE), MODULE_RADIUS, color)

    def _draw_pill(self, cr, pill, blurred: cairo.ImageSurface | None):
        if blurred:
            tint = theme_color(self, "glass-tint")
            shine = theme_color(self, "glass-shine")
            draw_glass_pane(cr, pill, blurred, tint, shine, GLASS_TINT_ALPHA)
        else:
            draw_opaque_pane(cr, pill, theme_color(self, "shadow"))

        zoom = self._get_zoom()
        x, y, width, _, _ = pill
        cr.save()
        cr.translate(x, y)
        cr.scale(zoom, zoom)
        cr.translate(PILL_PADDING, PILL_PADDING)
        top = 0
        for line, color in self._get_lines(self._shown[1]):
            _, line_height = get_size(line)
            self._draw_text(cr, line, 0, top + line_height / 2, color)
            top += line_height
        self._draw_player(cr, top + PLAYER_GAP, width / zoom - 2 * PILL_PADDING)
        cr.restore()

    def _draw_player(self, cr, top: float, width: float):
        button = (0, top, PLAY_WIDTH, PLAY_HEIGHT)
        self._fill_rect(cr, button, PLAY_HEIGHT / 2, "primary")
        play = self._icon(icons.material.play_material, 24)
        play_x = (PLAY_WIDTH - get_size(play)[0]) / 2
        self._draw_text(cr, play, play_x, top + PLAY_HEIGHT / 2, "on-primary")

        bar_width = width - PLAY_WIDTH - PLAYER_GAP
        elapsed, total = (
            self._text(time, 12, self._shown[1], wght=500) for time in ("1:50", "3:20")
        )
        total_width, text_height = get_size(total)
        text_middle = top + PLAY_HEIGHT - text_height / 2
        cr.save()
        cr.translate(PLAY_WIDTH + PLAYER_GAP, 0)
        self._draw_seek_bar(cr, bar_width, top + HANDLE_HEIGHT / 2)
        for text, x in ((elapsed, 0), (total, bar_width - total_width)):
            self._draw_text(cr, text, x, text_middle, "on-surface-variant")
        cr.restore()

    def _draw_seek_bar(self, cr, width: float, middle: float):
        cap = SEEK_BAR_STROKE / 2
        handle = width * 0.55
        wave_end = handle - 2 * SEEK_BAR_STROKE
        # it rolls along while the scale changes
        phase = self._shown[0] * math.tau
        cr.set_line_width(SEEK_BAR_STROKE)
        cr.set_line_cap(cairo.LineCap.ROUND)

        self._set_color(cr, "primary")
        cr.new_path()
        for x in range(round(cap), round(wave_end) + 1):
            wave = math.sin(x / WAVELENGTH * math.tau + phase)
            cr.line_to(x, middle + WAVE_HEIGHT * wave)
        cr.stroke()
        cr.move_to(handle, middle - HANDLE_HEIGHT / 2 + cap)
        cr.line_to(handle, middle + HANDLE_HEIGHT / 2 - cap)
        cr.stroke()

        self._set_color(cr, "primary", 0.3)
        cr.move_to(handle + 2 * SEEK_BAR_STROKE, middle)
        cr.line_to(width - cap, middle)
        cr.stroke()

    def _get_lines(self, font_scale: float) -> list[tuple[Pango.Layout, str]]:
        return [
            (self._text(text, size, font_scale, wght=weight, ROND=100), color)
            for text, size, weight, color in (
                ("Actual size", 24, 700, "tertiary"),
                ("Most of the text", 15, 500, "on-surface"),
                ("And the tiny bits", 12, 500, "on-surface-variant"),
            )
        ]

    def _measure_pill(self, font_scale: float) -> tuple[float, float]:
        sizes = [get_size(line) for line, _ in self._get_lines(font_scale)]
        width = max(width for width, _ in sizes)
        height = sum(height for _, height in sizes) + PLAYER_GAP + PLAY_HEIGHT
        return width + 2 * PILL_PADDING, height + 2 * PILL_PADDING

    def _is_shrinking(self) -> bool:
        ui_scale, font_scale = self._target
        _, height = self._measure_pill(font_scale)
        _, current_height = self._measure_pill(FONT_SCALE)
        return height * ui_scale < current_height * UI_SCALE

    # everything here is already in the current scale
    def _get_zoom(self) -> float:
        return self._shown[0] / UI_SCALE

    def _draw_current_outline(self, cr, pill, dock_top: float):
        width, height = self._measure_pill(FONT_SCALE)
        # both grow up from the dock
        x, y, pill_width, pill_height, _ = pill
        outline = (
            x + (pill_width - width) / 2,
            y + pill_height - height,
            width,
            height,
            PILL_RADIUS,
        )
        frame_width = self.get_allocated_width()
        cr.save()
        # only above the dock, not across its modules
        cr.rectangle(0, 0, frame_width, dock_top)
        cr.clip()
        # and only outside the pill, not across its text
        cr.rectangle(0, 0, frame_width, y + pill_height)
        rounded_rect(cr, *pill)
        cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
        cr.clip()
        rounded_rect(cr, *outline)
        self._set_color(cr, "on-primary-fixed", 0.7)
        cr.set_line_width(scaled(1.5))
        cr.set_dash([scaled(5), scaled(4)])
        cr.stroke()
        cr.restore()

    def _fill_rect(self, cr, rect, radius: float, color: str):
        rounded_rect(cr, *rect, radius)
        self._set_color(cr, color)
        cr.fill()

    def _icon(self, icon, size: float) -> Pango.Layout:
        return self._text(
            icon.symbol(), size, self._shown[1], Font.MATERIAL_SYMBOLS, FILL=1, wght=600
        )

    def _text(
        self,
        text: str,
        size: float,
        font_scale: float,
        family=Font.GOOGLE_SANS_FLEX,
        **variations: int,
    ) -> Pango.Layout:
        layout = self.create_pango_layout(text)
        font = Pango.FontDescription()
        font.set_family(family)
        font.set_variations(",".join(f"{k}={v}" for k, v in variations.items()))
        font.set_absolute_size(size * UI_SCALE * font_scale * Pango.SCALE)
        layout.set_font_description(font)
        return layout

    def _draw_text(self, cr, layout, x: float, middle: float, color: str):
        self._set_color(cr, color)
        cr.move_to(x, middle - get_size(layout)[1] / 2)
        PangoCairo.show_layout(cr, layout)

    def _set_color(self, cr, name: str, alpha: float = 1):
        color = theme_color(self, name)
        cr.set_source_rgba(color.red, color.green, color.blue, color.alpha * alpha)


def is_light_mode() -> bool:
    return state.get(["theme", "mode"]) == "light"


def get_size(layout: Pango.Layout) -> tuple[float, float]:
    width, height = layout.get_size()
    return width / Pango.SCALE, height / Pango.SCALE


def trace_centered(cr, polygon: RoundedPolygon, size: float):
    cr.scale(size, size)
    cr.translate(-0.5, -0.5)
    trace_polygon(cr, polygon)
