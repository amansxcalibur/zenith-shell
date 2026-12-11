from fabric.widgets.box import Box
from fabric.widgets.label import Label
from fabric.widgets.button import Button
from fabric.core.service import Signal
from fabric.widgets.overlay import Overlay
from fabric.widgets.eventbox import EventBox
from fabric.widgets.scrolledwindow import ScrolledWindow

import icons

from config.config import DASHBOARD_TILES

from modules.tile import TILE_WIDTHS, paginate

from utils.ui_scale import scaled, scaled_font
from utils.cursor import add_hover_cursor
from utils.helpers import set_style_class

from widgets.variable_font_label import VariableIconLabel

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # type: ignore

DRAG_THRESHOLD = 6
TILE_HEIGHT = scaled(62)
TRAY_PADDING = scaled(6)
SECTION_GAP = scaled(8)
HEADING_GAP = scaled(4)
EMPTY_TRAY_HEIGHT = scaled(40)
GLIDE_US = 220_000
ICON_SLOT = scaled(50)


class TileEditor(Box):
    @Signal
    def changed(self, tiles: object) -> None: ...

    @Signal
    def done(self) -> None: ...

    def __init__(self, tile_icons: dict, pinned: list, spacing: int, **kwargs):
        super().__init__(
            name="tile-editor", orientation="v", spacing=scaled(6), **kwargs
        )
        self.spacing = spacing
        self.tiles: list[dict] = []
        self.row_width = 0
        self.views_before_hiding = {}
        self.chips = {
            tile_id: TileChip(tile_id, icon, DASHBOARD_TILES[tile_id])
            for tile_id, icon in tile_icons.items()
        }
        self.pinned_chips = [
            TileChip(
                None,
                icon,
                name,
                icon_look=icon_look,
                style_classes="pinned",
            )
            for icon, name, icon_look in pinned
        ]
        self.pinned_widths: list[int] = []
        self.slots = {}
        self.drawn_positions = {}
        self.glides = {}
        self.glide_tick_id = 0
        self.tray_heading_y = 0
        self.press = None
        self.dragged: TileChip | None = None
        self.grab_offset = (0, 0)

        # boxes can't animate moves, so place chips by hand
        self.canvas = Gtk.Fixed()
        self.tray_hint = Label(
            name="tile-editor-heading",
            label="Drop a toggle here to hide it",
            h_expand=True,
        )
        self.tray_hint.set_no_show_all(True)
        self.tray_outline = Box(name="tile-editor-tray", children=self.tray_hint)
        self.tray_heading = Label(name="tile-editor-heading", label="Hidden")
        for widget in (
            self.tray_outline,
            self.tray_heading,
            *self.pinned_chips,
            *self.chips.values(),
        ):
            self.canvas.put(widget, 0, 0)

        self.drag_area = EventBox(
            events=["button-press", "button-release", "pointer-motion"],
            child=self.canvas,
        )
        self.drag_area.set_above_child(True)
        self.drag_area.connect("button-press-event", self.on_press)
        self.drag_area.connect("motion-notify-event", self.on_motion)
        self.drag_area.connect("button-release-event", self.on_release)
        add_hover_cursor(self.drag_area, "grab")

        self.header = Box(
            name="tile-editor-header",
            spacing=scaled(8),
            children=[
                Label(
                    name="tile-editor-heading",
                    label="Drag to move or hide, tap for mini or maxi",
                    h_align="start",
                    h_expand=True,
                ),
                add_hover_cursor(
                    Button(
                        name="tile-editor-done",
                        label="Done",
                        # emit
                        on_clicked=lambda *_: self.done(),
                    )
                ),
            ],
        )
        self.scroller = ScrolledWindow(
            h_scrollbar_policy="never",
            v_scrollbar_policy="automatic",
            v_expand=True,
            child=self.drag_area,
        )
        self.children = [self.header, self.scroller]

    def place_tiles_at(self, y: int):
        header = self.header.get_preferred_height().natural_height
        self.scroller.set_margin_top(max(0, y - header - self.get_spacing()))

    def edit(self, tiles: list[dict], row_width: int, pinned_widths: list[int]):
        self.tiles = [dict(tile) for tile in tiles]
        self.row_width = row_width
        self.pinned_widths = pinned_widths
        self.layout(should_glide=False)

    def layout(self, should_glide: bool = True):
        pitch = TILE_HEIGHT + self.spacing
        row_count = len(paginate(self.tiles, self.row_width))
        self.slots = self._get_row_slots(self.tiles)
        for tile in self.tiles:
            self.chips[tile["id"]].set_view(tile["view"])
        x = 0
        for chip, width in zip(self.pinned_chips, self.pinned_widths):
            chip.set_view("maxi")
            chip.set_size_request(width, TILE_HEIGHT)
            self.canvas.move(chip, x, 0)
            x += width + self.spacing
        rows_height = self._get_rows_top() + max(row_count, 1) * pitch - self.spacing

        canvas_height = self.get_canvas_height()
        self.tray_heading_y = max(rows_height + SECTION_GAP, canvas_height // 2)
        tray_y = (
            self.tray_heading_y
            + self.tray_heading.get_preferred_height().natural_height
            + HEADING_GAP
        )
        shown = {tile["id"] for tile in self.tiles}
        hidden = [tile_id for tile_id in self.chips if tile_id not in shown]
        x, y = TRAY_PADDING, tray_y + TRAY_PADDING
        for tile_id in hidden:
            view = self.views_before_hiding.get(tile_id, "mini")
            self.chips[tile_id].set_view(view, is_hidden=True)
            width = TILE_WIDTHS[view]
            if x > TRAY_PADDING and x + width > self.row_width - TRAY_PADDING:
                x, y = TRAY_PADDING, y + pitch
            self.slots[tile_id] = (x, y)
            x += width + self.spacing
        tray_height = max(
            y + TILE_HEIGHT + TRAY_PADDING - tray_y if hidden else EMPTY_TRAY_HEIGHT,
            canvas_height - tray_y,
        )

        self.canvas.move(self.tray_heading, 0, self.tray_heading_y)
        self.canvas.move(self.tray_outline, 0, tray_y)
        self.tray_outline.set_size_request(self.row_width, tray_height)
        self.canvas.set_size_request(self.row_width, tray_y + tray_height)
        self.canvas.show_all()
        self.tray_hint.set_visible(not hidden)
        for tile_id, (x, y) in self.slots.items():
            chip = self.chips[tile_id]
            if chip is not self.dragged:
                self._glide(chip, x, y, should_glide)

    def get_canvas_height(self) -> int:
        _, height = self.get_size_request()
        if height <= 0:
            return 0
        header = self.header.get_preferred_height().natural_height
        return height - header - self.get_spacing() - self.scroller.get_margin_top()

    def on_press(self, _widget, event) -> bool:
        if event.button != 1:
            return False
        chip = self._get_chip_at(event.x, event.y)
        if chip is not None:
            self.press = (chip, event.x, event.y)
        return True

    def on_motion(self, _widget, event) -> bool:
        if self.dragged is None and self.press is not None:
            chip, x, y = self.press
            if abs(event.x - x) + abs(event.y - y) >= DRAG_THRESHOLD:
                self._start_drag(chip, x, y)
        if self.dragged is None:
            return False
        # rearrange first, the canvas may have changed height
        self._move_dragged_to(event.x, event.y)
        offset_x, offset_y = self.grab_offset
        self._place_dragged(event.x - offset_x, event.y - offset_y)
        return True

    def on_release(self, _widget, event) -> bool:
        if event.button != 1:
            return False
        if self.dragged is not None:
            self._end_drag()
        elif self.press is not None:
            self._tap(self.press[0])
        self.press = None
        return True

    def _start_drag(self, chip, x: float, y: float):
        self.dragged = chip
        self.glides.pop(chip, None)
        chip_x, chip_y = self.drawn_positions[chip]
        self.grab_offset = (x - chip_x, y - chip_y)
        chip.add_style_class("dragging")
        # re-add so Fixed draws it on top
        self.canvas.remove(chip)
        self.canvas.put(chip, int(chip_x), int(chip_y))

    def _move_dragged_to(self, x: float, y: float):
        tile_id = self.dragged.tile_id
        others = [tile for tile in self.tiles if tile["id"] != tile_id]
        if self._is_over_tray(y):
            tiles = others
        else:
            tile = self._get_tile(tile_id) or {
                "id": tile_id,
                "view": self.views_before_hiding.get(tile_id, "mini"),
            }
            tiles = self._get_closest_order(x, y, others, tile)
        if tiles == self.tiles:
            return
        for tile in self.tiles:
            self.views_before_hiding[tile["id"]] = tile["view"]
        self.tiles = tiles
        self.layout()

    def _place_dragged(self, x: float, y: float):
        # a Fixed grows to fit its children, and the dashboard with it
        _, height = self.canvas.get_size_request()
        width = TILE_WIDTHS[self.dragged.view]
        x = min(max(x, 0), self.row_width - width)
        y = min(max(y, 0), height - TILE_HEIGHT)
        self._place(self.dragged, x, y)

    def _end_drag(self):
        chip, self.dragged = self.dragged, None
        chip.remove_style_class("dragging")
        self._glide(chip, *self.slots[chip.tile_id])
        self._commit()

    def _tap(self, chip):
        tile = self._get_tile(chip.tile_id)
        if tile is None:
            self.tiles.append(
                {
                    "id": chip.tile_id,
                    "view": self.views_before_hiding.get(chip.tile_id, "mini"),
                }
            )
        else:
            tile["view"] = "maxi" if tile["view"] == "mini" else "mini"
        self.layout()
        self._commit()

    def _glide(self, chip, x: float, y: float, should_glide: bool = True):
        current = self.drawn_positions.get(chip)
        if not should_glide or current is None or not self.canvas.get_mapped():
            self.glides.pop(chip, None)
            self._place(chip, x, y)
            return
        heading_to = self.glides[chip][1] if chip in self.glides else current
        if heading_to == (x, y):
            return
        self.glides[chip] = (current, (x, y), GLib.get_monotonic_time())
        if not self.glide_tick_id:
            self.glide_tick_id = self.canvas.add_tick_callback(self._on_glide_tick)

    def _on_glide_tick(self, *_) -> bool:
        now = GLib.get_monotonic_time()
        for chip, (start, end, began) in list(self.glides.items()):
            progress = min(1.0, (now - began) / GLIDE_US)
            eased = 1 - (1 - progress) ** 3
            self._place(
                chip,
                start[0] + (end[0] - start[0]) * eased,
                start[1] + (end[1] - start[1]) * eased,
            )
            if progress >= 1:
                del self.glides[chip]
        if self.glides:
            return True
        self.glide_tick_id = 0
        return False

    def _place(self, chip, x: float, y: float):
        self.drawn_positions[chip] = (x, y)
        self.canvas.move(chip, round(x), round(y))

    def _get_closest_order(
        self, x: float, y: float, others: list[dict], tile: dict
    ) -> list[dict]:
        # pointer only, so a reflowing row can't flip-flop
        offset_x, offset_y = self.grab_offset
        width = TILE_WIDTHS[tile["view"]]
        pitch = TILE_HEIGHT + self.spacing
        held_x = x - offset_x + width / 2
        held_row = (y - offset_y + TILE_HEIGHT / 2 - self._get_rows_top()) // pitch
        best, best_score = others, None
        for index in range(len(others) + 1):
            tiles = [*others[:index], tile, *others[index:]]
            slot_x, slot_y = self._get_row_slots(tiles)[tile["id"]]
            slot_row = (slot_y - self._get_rows_top()) // pitch
            score = (abs(slot_row - held_row), abs(slot_x + width / 2 - held_x))
            if best_score is None or score < best_score:
                best, best_score = tiles, score
        return best

    def _get_row_slots(self, tiles: list[dict]) -> dict:
        slots = {}
        top = self._get_rows_top()
        for row_number, page in enumerate(paginate(tiles, self.row_width)):
            x = 0
            for tile in page:
                slots[tile["id"]] = (x, top + row_number * (TILE_HEIGHT + self.spacing))
                x += TILE_WIDTHS[tile["view"]] + self.spacing
        return slots

    def _get_rows_top(self) -> int:
        return TILE_HEIGHT + self.spacing if self.pinned_widths else 0

    def _is_over_tray(self, y: float) -> bool:
        return y >= self.tray_heading_y

    def _get_chip_at(self, x: float, y: float):
        for chip, (chip_x, chip_y) in self.drawn_positions.items():
            if (
                chip_x <= x < chip_x + TILE_WIDTHS[chip.view]
                and chip_y <= y < chip_y + TILE_HEIGHT
            ):
                return chip
        return None

    def _get_tile(self, tile_id: str) -> dict | None:
        return next((tile for tile in self.tiles if tile["id"] == tile_id), None)

    def _commit(self):
        # emit
        self.changed([dict(tile) for tile in self.tiles])


class TileChip(Box):
    def __init__(
        self,
        tile_id: str | None,
        icon,
        name: str,
        icon_look: str = "plain",
        **kwargs,
    ):
        self.tile_id = tile_id
        self.icon = icon
        self.view = "mini"
        self.name_label = Label(label=name)
        icon_slot = Box(
            style_classes=f"tile-edit-icon-{icon_look}",
            v_align="center",
            children=VariableIconLabel(
                icon_text=icon.symbol(), font_size=scaled_font(20), h_expand=True
            ),
        )
        icon_slot.set_size_request(ICON_SLOT, ICON_SLOT)
        if icon_look == "art":
            # or the badge lands at the tile's bottom
            icon_slot = Overlay(
                v_align="center",
                child=icon_slot,
                overlays=VariableIconLabel(
                    style_classes="tile-edit-art-badge",
                    icon_text=icons.material.disc.symbol(),
                    font_size=scaled_font(12),
                    h_align="end",
                    v_align="end",
                ),
            )
        self.content = Box(
            spacing=scaled(6),
            h_expand=True,
            children=[icon_slot, self.name_label],
        )
        extra_classes = kwargs.pop("style_classes", [])
        if isinstance(extra_classes, str):
            extra_classes = [extra_classes]
        super().__init__(
            style_classes=["tile-edit-chip", *extra_classes],
            children=self.content,
            **kwargs,
        )

    def set_view(self, view: str, is_hidden: bool = False):
        self.view = view
        set_style_class(self, "mini", view == "mini")
        set_style_class(self, "maxi", view == "maxi")
        set_style_class(self, "hidden", is_hidden)
        self.name_label.set_no_show_all(view == "mini")
        self.name_label.set_visible(view != "mini")
        self.content.set_halign(Gtk.Align.CENTER if view == "mini" else Gtk.Align.START)
        self.set_size_request(TILE_WIDTHS[view], TILE_HEIGHT)
