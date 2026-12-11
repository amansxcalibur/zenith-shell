import math
from weakref import WeakSet
from collections.abc import Callable

from fabric.widgets.box import Box

from utils.ui_scale import scaled

from widgets.graphs import rounded_rect

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib, Gdk  # type: ignore

FRAME_MS = 16
EASE_PER_FRAME = 0.28  # share of the remaining distance covered each frame
SETTLED = 0.002
OVERHANG = scaled(2)  # the padding around the buttons in workspaces.css
LONE_EXTRA = scaled(1)  # a lone pill is a circle plus this much


class OccupiedBackdrop(Box):
    def __init__(
        self,
        child: Gtk.Widget,
        get_buttons: Callable[[], list],
        vertical: bool = False,
    ):
        super().__init__(
            style_classes="occupied-backdrop",
            orientation="v" if vertical else "h",
            children=child,
        )
        self.get_buttons = get_buttons
        self.vertical = vertical
        self.occupied_ids: set[int] = set()
        self.rects: list[dict] = []
        self.hover: dict[int, list[float]] = {}  # button id -> [alpha, target]
        self.hooked_buttons = WeakSet()
        self.timer = None

        self.connect("size-allocate", lambda *_: self.retarget())

    def set_occupied(self, occupied_ids: set[int]):
        self.occupied_ids = occupied_ids
        self.retarget()

    def hook_hover(self):
        for button in self.get_buttons():
            if button in self.hooked_buttons:
                continue
            self.hooked_buttons.add(button)
            button.connect("enter-notify-event", self.set_hovered, button, 1.0)
            button.connect("leave-notify-event", self.set_hovered, button, 0.0)

    def set_hovered(self, _, _event, button, target: float):
        self.hover.setdefault(button.id, [0.0, 0.0])[1] = target
        self.start_animation()

    def retarget(self):
        self.hook_hover()
        runs = self.find_runs()

        unclaimed = [r for r in self.rects if r["alpha"] > 0 or r["t_alpha"] > 0]
        for start, end in runs:
            rect = self.take_closest_rect(unclaimed, start, end)
            if rect is None:
                # new runs fade in right where they belong
                rect = {"start": start, "end": end, "alpha": 0.0}
                self.rects.append(rect)
            rect.update({"t_start": start, "t_end": end, "t_alpha": 1.0})
        for rect in unclaimed:
            rect["t_alpha"] = 0.0

        self.start_animation()

    def find_runs(self) -> list[tuple[int, int]]:
        runs = []
        run_start = None
        for i, button in enumerate(self.get_buttons()):
            if button.id in self.occupied_ids:
                if run_start is None:
                    run_start = i
            elif run_start is not None:
                runs.append((run_start, i - 1))
                run_start = None
        if run_start is not None:
            runs.append((run_start, len(self.get_buttons()) - 1))
        return runs

    def take_closest_rect(self, candidates: list[dict], start: int, end: int):
        # pick by overlap so merging or splitting runs doesn't swap which pill is which
        best, best_overlap = None, 0.0
        for rect in candidates:
            overlap = min(rect["end"], end) - max(rect["start"], start)
            if overlap >= 0 and (best is None or overlap > best_overlap):
                best, best_overlap = rect, overlap
        if best is not None:
            candidates.remove(best)
        return best

    def start_animation(self):
        if self.timer is None:
            self.timer = GLib.timeout_add(FRAME_MS, self.step_animation)

    def step_animation(self):
        moving = False
        for rect in self.rects:
            for key in ("start", "end", "alpha"):
                gap = rect[f"t_{key}"] - rect[key]
                if abs(gap) < SETTLED:
                    rect[key] = rect[f"t_{key}"]
                else:
                    rect[key] += gap * EASE_PER_FRAME
                    moving = True

        for state in self.hover.values():
            gap = state[1] - state[0]
            if abs(gap) < SETTLED:
                state[0] = state[1]
            else:
                state[0] += gap * EASE_PER_FRAME
                moving = True

        self.rects = [r for r in self.rects if r["alpha"] > 0 or r["t_alpha"] > 0]
        self.hover = {k: v for k, v in self.hover.items() if v[0] > 0 or v[1] > 0}
        self.queue_draw()
        if moving:
            return True
        self.timer = None
        return False

    def do_draw(self, cr):
        self.draw_backdrops(cr)
        self.draw_hover(cr)
        return Gtk.Box.do_draw(self, cr)

    def draw_backdrops(self, cr):
        for rect in self.get_rects():
            self.draw_pill(cr, rect[:4], rect[4])

    def draw_hover(self, cr):
        if not self.hover:
            return

        spans = self.get_button_spans()
        if not spans:
            return

        context = self.get_style_context()
        tint = context.get_property("border-top-color", self.get_state_flags())
        cross_low, cross_size = self.get_cross_span()

        for i, button in enumerate(self.get_buttons()):
            alpha = self.hover.get(button.id, (0.0,))[0]
            if alpha <= 0 or i >= len(spans):
                continue
            box = self.get_box(spans[i][0], spans[i][1], cross_low, cross_size)
            if button.id in self.occupied_ids:
                Gdk.cairo_set_source_rgba(cr, with_alpha(tint, alpha))
                rounded_rect(cr, *box, min(box[2], box[3]) / 2)
                cr.fill()
            else:
                # an empty workspace lights up as a pill of its own
                self.draw_pill(cr, box, alpha)

    def draw_pill(self, cr, box, alpha: float):
        x, y, w, h = box
        context = self.get_style_context()
        state = self.get_state_flags()
        fill = context.get_color(state)
        edge = context.get_property("border-bottom-color", state)
        radius = min(w, h) / 2

        Gdk.cairo_set_source_rgba(cr, with_alpha(fill, alpha))
        rounded_rect(cr, x, y, w, h, radius)
        cr.fill()

        if edge.alpha > 0:
            # inside the fill, like the inset ring on other modules
            Gdk.cairo_set_source_rgba(cr, with_alpha(edge, alpha))
            cr.set_line_width(1)
            rounded_rect(cr, x + 0.5, y + 0.5, w - 1, h - 1, radius)
            cr.stroke()

    def get_box(
        self,
        low: float,
        high: float,
        cross_low: float,
        cross_size: float,
        overhang: float = OVERHANG,
    ):
        low, high = low - overhang, high + overhang
        if self.vertical:
            return (cross_low, low, cross_size, high - low)
        return (low, cross_low, high - low, cross_size)

    def get_rects(self) -> list[tuple[float, float, float, float, float]]:
        spans = self.get_button_spans()
        if not spans:
            return []

        cross_low, cross_size = self.get_cross_span()
        lone = self.get_lone_overhang(spans, cross_size)
        rects = []
        for rect in self.rects:
            if rect["alpha"] <= 0:
                continue
            low = interpolate(spans, rect["start"], 0)
            high = interpolate(spans, rect["end"], 1)
            reach = max(0.0, min(rect["end"] - rect["start"], 1.0))
            overhang = lone + (OVERHANG - lone) * reach
            box = self.get_box(low, high, cross_low, cross_size, overhang)
            rects.append((*box, rect["alpha"]))
        return rects

    def get_lone_overhang(self, spans: list[tuple[float, float]], cross_size: float):
        button_size = spans[0][1] - spans[0][0]
        return (cross_size + LONE_EXTRA - button_size) / 2

    def get_button_spans(self) -> list[tuple[float, float]]:
        spans = []
        for button in self.get_buttons():
            origin = button.translate_coordinates(self, 0, 0)
            if origin is None:
                continue
            x, y = origin
            if self.vertical:
                spans.append((y, y + button.get_allocated_height()))
            else:
                spans.append((x, x + button.get_allocated_width()))
        return spans

    def get_cross_span(self) -> tuple[float, float]:
        buttons = self.get_buttons()
        if not buttons:
            return 0, 0
        button = buttons[0]
        x, y = button.translate_coordinates(self, 0, 0) or (0, 0)
        if self.vertical:
            return x, button.get_allocated_width()
        return y, button.get_allocated_height()


def with_alpha(color: Gdk.RGBA, alpha: float) -> Gdk.RGBA:
    return Gdk.RGBA(color.red, color.green, color.blue, color.alpha * alpha)


def interpolate(spans: list[tuple[float, float]], index: float, edge: int) -> float:
    # edge 0 is where a button starts, 1 where it ends; fractions slide between buttons
    index = max(0.0, min(index, len(spans) - 1))
    below = math.floor(index)
    fraction = index - below
    above = min(below + 1, len(spans) - 1)
    return spans[below][edge] + (spans[above][edge] - spans[below][edge]) * fraction
