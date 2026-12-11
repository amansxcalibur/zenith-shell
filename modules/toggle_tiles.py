from loguru import logger

from fabric.widgets.box import Box
from fabric.widgets.stack import Stack
from fabric.widgets.button import Button
from fabric.widgets.overlay import Overlay
from fabric.widgets.eventbox import EventBox

import icons

from config.config import config, clean_dashboard_tiles

from modules.tile_editor import TileEditor
from modules.theme.tile import ThemeSwitchTile
from modules.tile import TILE_SPACING, paginate
from modules.notifications.notification import NotificationTile
from modules.quick_toggles import CaffeineTile, GameModeTile, AirplaneModeTile

from utils.ui_scale import scaled
from utils.helpers import set_style_class

from gi.repository import Gdk, GLib  # type: ignore

TOGGLE_TILES = {
    "silent": NotificationTile,
    "dark_theme": ThemeSwitchTile,
    "airplane": AirplaneModeTile,
    "caffeine": CaffeineTile,
    "game_mode": GameModeTile,
}
FALLBACK_ROW_WIDTH = scaled(574)
DOTS_OUTSET = scaled(10)  # into the dashboard's 13px padding
DOTS_LINGER_MS = 1500


class ToggleTiles(Box):
    def __init__(self, top_row: Box, **kwargs):
        super().__init__(orientation="v", **kwargs)
        self.tiles = get_configured_tiles()
        self.top_row = top_row
        self.widgets = {}
        self.row_width = FALLBACK_ROW_WIDTH
        self.page_index = 0
        self._scrolled = 0.0  # touchpads scroll in fractions

        self.page_stack = Stack(
            transition_type="slide-up-down", transition_duration=200
        )
        self.page_stack.set_vhomogeneous(True)
        self.page_dots = Box(orientation="v")
        self.page_dots_area = EventBox(
            name="toggle-page-dots",
            events=["enter-notify", "leave-notify"],
            child=self.page_dots,
        )
        self.page_count = 0
        self.page_dots_rect = (0, 0, 0, 0)
        self._hide_dots_id = 0
        scroller = EventBox(
            events=["scroll", "smooth-scroll", "enter-notify", "leave-notify"],
            child=self.page_stack,
        )
        scroller.connect("scroll-event", self.on_scroll)
        for area in (scroller, self.page_dots_area):
            area.connect("enter-notify-event", lambda *_: self.reveal_page_dots())
            area.connect("leave-notify-event", self.on_leave)
        self.pager = Box(children=scroller)
        self.pager.connect("map", lambda *_: self.on_pager_mapped())
        self.pager.connect("unmap", lambda *_: self.on_pager_unmapped())

        self.editor = TileEditor(
            {name: tile.ICON for name, tile in TOGGLE_TILES.items()},
            [
                (icons.material.wifi, "Wi-Fi", "plain"),
                (icons.material.bluetooth, "Bluetooth", "button"),
                (icons.material.music_note, "Media", "art"),
            ],
            TILE_SPACING,
        )
        self.editor.connect("changed", lambda _, tiles: self.save_tiles(tiles))
        self.add(self.pager)

        top_row.connect("size-allocate", self.on_top_row_allocated)
        self.show_tiles()

    def start_editing(self):
        self.editor.edit(self.tiles, self.row_width, self.get_top_row_widths())

    def get_top_row_widths(self) -> list[int]:
        return [child.get_allocated_width() for child in self.top_row.get_children()]

    def save_tiles(self, tiles: list[dict]):
        self.tiles = tiles
        config.set("dashboard.tiles", tiles)
        self.show_tiles()

    def show_tiles(self):
        for page in self.page_stack.get_children():
            for row in page.get_children():
                if row is not self.top_row:
                    for widget in row.get_children():
                        row.remove(widget)
                page.remove(row)
            self.page_stack.remove(page)
        for dot in self.page_dots.get_children():
            self.page_dots.remove(dot)

        rows = [self.build_row(tiles) for tiles in paginate(self.tiles, self.row_width)]
        pages = [[self.top_row, *rows[:1]]]
        pages += [rows[i : i + 2] for i in range(1, len(rows), 2)]
        for page in pages:
            self.page_stack.add(
                Box(orientation="v", spacing=TILE_SPACING, children=page)
            )

        if len(pages) > 1:
            for index in range(len(pages)):
                self.page_dots.add(
                    Button(
                        style_classes="stack-dot",
                        on_clicked=lambda *_, i=index: self.show_page(i),
                    )
                )
        self.page_count = len(pages)
        self.page_stack.show_all()
        self.page_dots.show_all()
        self.update_page_dots_visibility()
        self.show_page(min(self.page_index, max(len(pages) - 1, 0)))

    def build_row(self, tiles: list[dict]) -> Box:
        row = Box(spacing=TILE_SPACING)
        for tile in tiles:
            widget = self.widgets.get(tile["id"])
            if widget is None:
                widget = self.widgets[tile["id"]] = TOGGLE_TILES[tile["id"]]()
            widget.set_view(tile["view"])
            row.add(widget)
        return row

    def show_page(self, index: int):
        pages = self.page_stack.get_children()
        if not pages:
            return
        self.page_index = index
        self.page_stack.set_visible_child(pages[index])
        for i, dot in enumerate(self.page_dots.get_children()):
            set_style_class(dot, "active", i == index)
        if self.pager.get_mapped():
            self.reveal_page_dots(linger=True)

    def add_page_dots_over(self, child) -> Overlay:
        overlay = Overlay(child=child, overlays=self.page_dots_area)
        overlay.connect("get-child-position", self.place_page_dots)
        overlay.connect_after("size-allocate", self.clip_around_page_dots)
        return overlay

    def on_pager_mapped(self):
        self.update_page_dots_visibility()
        self.reveal_page_dots(linger=True)

    def on_pager_unmapped(self):
        self.update_page_dots_visibility()
        self.hide_page_dots()

    def update_page_dots_visibility(self):
        self.page_dots_area.set_visible(self.page_count > 1 and self.pager.get_mapped())

    def reveal_page_dots(self, linger: bool = False):
        self.cancel_hiding_page_dots()
        self.page_dots_area.add_style_class("shown")
        if linger:
            self._hide_dots_id = GLib.timeout_add(DOTS_LINGER_MS, self.hide_page_dots)

    def on_leave(self, _widget, event):
        # moving onto a dot isn't leaving
        if event.detail == Gdk.NotifyType.INFERIOR:
            return
        self.cancel_hiding_page_dots()
        self._hide_dots_id = GLib.timeout_add(DOTS_LINGER_MS, self.hide_page_dots)

    def hide_page_dots(self):
        self._hide_dots_id = 0
        self.page_dots_area.remove_style_class("shown")
        return False

    def cancel_hiding_page_dots(self):
        if self._hide_dots_id:
            GLib.source_remove(self._hide_dots_id)
            self._hide_dots_id = 0

    def place_page_dots(self, overlay, dots, rect) -> bool:
        if dots is not self.page_dots_area:
            return False
        coords = self.pager.translate_coordinates(overlay, 0, 0) or (0, 0)
        width = dots.get_preferred_width().natural_width
        height = dots.get_preferred_height().natural_height
        rect.x = coords[0] + self.pager.get_allocated_width() + DOTS_OUTSET - width
        rect.y = coords[1] + (self.pager.get_allocated_height() - height) // 2
        rect.width, rect.height = width, height
        self.page_dots_rect = (rect.x, rect.y, width, height)
        return True

    def clip_around_page_dots(self, overlay, allocation):
        if not self.page_dots_area.get_visible():
            return
        # Overlay clips to itself, which would hide the dots
        x, y, width, height = self.page_dots_rect
        dots = Gdk.Rectangle()
        dots.x, dots.y = allocation.x + x, allocation.y + y
        dots.width, dots.height = width, height
        overlay.set_clip(Gdk.rectangle_union(overlay.get_clip(), dots))

    def on_scroll(self, _widget, event) -> bool:
        if self.page_count < 2:
            return False
        if event.direction == Gdk.ScrollDirection.SMOOTH:
            self._scrolled += event.delta_y + event.delta_x
            if abs(self._scrolled) < 1:
                return True
            step = 1 if self._scrolled > 0 else -1
            self._scrolled = 0.0
        elif event.direction in (Gdk.ScrollDirection.DOWN, Gdk.ScrollDirection.RIGHT):
            step = 1
        else:
            step = -1
        self.show_page(max(0, min(self.page_count - 1, self.page_index + step)))
        return True

    def on_top_row_allocated(self, _widget, allocation):
        if allocation.width == self.row_width:
            return
        self.row_width = allocation.width
        # not mid-allocation
        GLib.idle_add(self._repaginate)

    def _repaginate(self):
        self.show_tiles()
        if self.editor.get_mapped():
            self.editor.edit(self.tiles, self.row_width, self.get_top_row_widths())
        return False

    def close(self):
        self.show_page(0)
        for widget in self.widgets.values():
            widget.close()


def get_configured_tiles() -> list[dict]:
    entries = config.get("dashboard.tiles")
    tiles = clean_dashboard_tiles(entries)
    if tiles != entries:
        logger.warning(
            "dashboard.tiles: showing {} (unknown or repeated ones left out)", tiles
        )
    return tiles
