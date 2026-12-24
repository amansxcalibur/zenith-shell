import math
import cairo
from enum import Enum
from loguru import logger
from typing import NamedTuple
from dataclasses import dataclass

from config.config import config

from utils.ui_scale import scaled

MODULE_SIZE = scaled(36)  # px, a module's height (or width on a side dock)
MODULE_RADIUS = scaled(18)  # px, the corners of a fully rounded module
# the compact dock: holes reach the screen edge and hovered modules rise, with
# their padding in styles/dock_widget.css. Any other padding is equal all around.
COMPACT_PADDING = 2  # as in the config, before scaling
COMPACT_MODULE_SIDE_PADDING = scaled(3)  # px, #dock-module's padding along the dock
COMPACT_HOLE_GAP = scaled(4)  # px around a raised module, as below it
CONFIG_PADDING: int = config.get("bar.PADDING")
DOCK_PADDING = scaled(CONFIG_PADDING)  # px around each module


def edge_band(config_padding: int) -> int:
    """Px of dock left between a hole's floor and the screen edge."""
    return 0 if config_padding == COMPACT_PADDING else scaled(4)


def get_side_gap(config_padding: int) -> int:
    if config_padding == COMPACT_PADDING:
        return COMPACT_MODULE_SIDE_PADDING
    return scaled(config_padding)


def get_hole_gap(config_padding: int) -> int:
    return COMPACT_HOLE_GAP if config_padding == COMPACT_PADDING else scaled(config_padding)


HOVER_STRIP = 2  # px along the screen edge that bring a hidden dock back
DOCK_EDGE_BAND = edge_band(CONFIG_PADDING)
HOLE_GAP = get_hole_gap(CONFIG_PADDING)
# how far a hole reaches into the neighbours' slots
HOLE_OUTSET = HOLE_GAP - get_side_gap(CONFIG_PADDING)
DOCK_THICKNESS = MODULE_SIZE + 2 * DOCK_PADDING + DOCK_EDGE_BAND
PILL_RADIUS = scaled(23)  # px, the pill's corners
PILL_WINDOW_PADDING = scaled(2)  # px, #pill-container's padding around the visible pill
# how far the pill's hole reaches past its window to leave DOCK_PADDING all around
PILL_HOLE_EXTRA = DOCK_PADDING - PILL_WINDOW_PADDING


class DockEdge(Enum):
    BOTTOM = "bottom"
    LEFT = "left"
    RIGHT = "right"


class DockInsets(NamedTuple):
    """Space the dock takes from each screen side."""

    left: int = 0
    right: int = 0
    bottom: int = 0


@dataclass(frozen=True)
class DockPlacement:
    edge: DockEdge

    @property
    def vertical(self) -> bool:
        return self.edge is not DockEdge.BOTTOM

    @property
    def orientation(self) -> str:
        return "v" if self.vertical else "h"

    @property
    def seats_pill(self) -> bool:
        """Only a bottom dock has room for the pill to sit inside it."""
        return self.edge is DockEdge.BOTTOM

    @property
    def layer_anchor(self) -> str:
        return {
            DockEdge.BOTTOM: "bottom left right",
            DockEdge.LEFT: "left top bottom",
            DockEdge.RIGHT: "right top bottom",
        }[self.edge]

    @property
    def style_class(self) -> str:
        return f"dock-{self.edge.value}"

    @property
    def thickness_style(self) -> str:
        side = "min-width" if self.vertical else "min-height"
        return f"{side}: {DOCK_THICKNESS}px;"

    def edge_room_style(self, edge: int) -> str:
        """Room for a border outside the dock: on the side facing the screen's
        centre for its top edge, and on the screen's side for the line that
        runs along a hole's floor, beneath what sits in the hole."""
        inner, outer = {
            DockEdge.BOTTOM: ("top", "bottom"),
            DockEdge.LEFT: ("right", "left"),
            DockEdge.RIGHT: ("left", "right"),
        }[self.edge]
        if not edge:
            return ""
        return f" padding-{inner}: {edge}px; padding-{outer}: {edge}px;"

    @property
    def module_padding_style(self) -> str | None:
        if CONFIG_PADDING == COMPACT_PADDING:
            return None  # the stylesheet's, which changes when raised

        # same gap all around, plus the band on the screen's side
        gap, outer = DOCK_PADDING, DOCK_PADDING + DOCK_EDGE_BAND
        top, right, bottom, left = {
            DockEdge.BOTTOM: (gap, gap, outer, gap),
            DockEdge.LEFT: (gap, gap, gap, outer),
            DockEdge.RIGHT: (gap, outer, gap, gap),
        }[self.edge]
        return f"padding: {top}px {right}px {bottom}px {left}px;"

    def expand_along(self) -> dict[str, bool]:
        """Widget kwargs that make a widget grow along the dock."""
        return {"v_expand": True} if self.vertical else {"h_expand": True}

    def transform(self, cr: cairo.Context, width: int, height: int) -> None:
        """
        Map dock space onto the widget. In dock space x runs along the dock
        (left to right, or top to bottom) and y is the distance from the edge
        that faces the screen's centre, so y = thickness is the screen edge.
        """
        if self.edge is DockEdge.LEFT:
            cr.translate(width, 0)
            cr.rotate(math.pi / 2)
        elif self.edge is DockEdge.RIGHT:
            cr.rotate(math.pi / 2)
            cr.scale(1, -1)

    def offscreen_shift(self, distance: float) -> tuple[float, float]:
        return {
            DockEdge.BOTTOM: (0, distance),
            DockEdge.LEFT: (-distance, 0),
            DockEdge.RIGHT: (distance, 0),
        }[self.edge]

    def edge_strip(self, thickness: int) -> cairo.RectangleInt:
        endless = 1 << 15  # clipped to the window
        start = thickness - HOVER_STRIP
        return cairo.RectangleInt(
            *{
                DockEdge.BOTTOM: (0, start, endless, HOVER_STRIP),
                DockEdge.LEFT: (0, 0, HOVER_STRIP, endless),
                DockEdge.RIGHT: (start, 0, HOVER_STRIP, endless),
            }[self.edge]
        )

    def visible_region(self, slide: float, width: int, height: int) -> cairo.Region:
        thickness = self.thickness(width, height)
        x, y = self.offscreen_shift(slide * thickness)
        region = cairo.Region(cairo.RectangleInt(round(x), round(y), width, height))
        region.union(self.edge_strip(thickness))
        region.intersect(cairo.RectangleInt(0, 0, width, height))
        return region

    def length(self, width: int, height: int) -> int:
        return height if self.vertical else width

    def thickness(self, width: int, height: int) -> int:
        return width if self.vertical else height

    def along(self, x: int, y: int, width: int, height: int) -> tuple[int, int]:
        """(start, size) of a rectangle on the dock's main axis."""
        return (y, height) if self.vertical else (x, width)


def current_placement() -> DockPlacement:
    position = config.get("bar.POSITION")
    try:
        return DockPlacement(DockEdge(position))
    except ValueError:
        logger.warning(f"Unsupported bar.POSITION {position!r}, using 'bottom'")
        return DockPlacement(DockEdge.BOTTOM)
