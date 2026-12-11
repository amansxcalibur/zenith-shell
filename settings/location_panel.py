import threading

from fabric.widgets.box import Box
from fabric.widgets.entry import Entry
from fabric.widgets.label import Label
from fabric.widgets.button import Button

import icons

from utils.ui_scale import scaled, fit_chars, scaled_font
from utils.geocoding import search_places

from widgets.tile_menu import TileMenuLoader
from widgets.growing_panel import ListPanel
from widgets.variable_font_label import VariableIconLabel

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk, GLib  # type: ignore

AUTO_KEY = "auto"
AUTO_LOCATION = {"name": "", "latitude": 0.0, "longitude": 0.0}


def get_location_key(location: dict) -> str:
    if not location.get("name"):
        return AUTO_KEY
    return f"{location['latitude']:.4f},{location['longitude']:.4f}"


class LocationPanel(ListPanel):
    MAX_CHARS = fit_chars(36)
    PADDING = scaled(5)

    def __init__(self, location: dict, **kwargs):
        super().__init__(name="location-panel", padding=self.PADDING, **kwargs)
        self.locations = {AUTO_KEY: AUTO_LOCATION}
        self._labels = {AUTO_KEY: "Automatic"}
        current = get_location_key(location)
        if current != AUTO_KEY:
            self.locations[current] = location
            self._labels[current] = location["name"]
        self.set_options(self._order_options({}, current), current)
        self.connect("unmap", lambda *_: self.close())

    def _build_content(self) -> Box:
        self.entry = Entry(name="settings-entry", h_expand=True)
        self.entry.set_placeholder_text("Search for a city")
        self.entry.set_width_chars(24)
        self.entry.connect("activate", lambda entry: self.search(entry.get_text()))
        self.entry.connect("key-press-event", self._on_entry_key)
        self.status = Label(style_classes="module-hint", h_align="end", visible=False)
        self.status.set_no_show_all(True)
        self.loader = TileMenuLoader()
        self.loader.set_halign(Gtk.Align.FILL)
        search = Box(
            name="location-search",
            orientation="v",
            spacing=scaled(6),
            children=[
                self.loader,
                self.status,
                Box(
                    name="settings-entry-container",
                    style_classes="settings-value",
                    spacing=scaled(8),
                    # gtk3 hides the placeholder on focus
                    children=[
                        VariableIconLabel(
                            icon_text=icons.material.search.symbol(),
                            font_size=scaled_font(16),
                        ),
                        self.entry,
                    ],
                ),
            ],
        )
        content = super()._build_content()
        content.pack_start(search, False, False, 0)
        # right above the pill
        content.reorder_child(search, 1)
        self.extras.append(search)
        return content

    def _build_row(self, on_clicked) -> Button:
        row = super()._build_row(on_clicked)
        # stretched rows snap narrower once they land
        row.set_halign(Gtk.Align.END)
        return row

    def open(self) -> None:
        super().open()
        self.entry.grab_focus()

    def close(self, landing: str | None = None) -> None:
        super().close(landing)
        if self._landing is not None:
            self.items[self._landing].add_style_class("landing")

    def _land(self) -> None:
        landed = self._landing
        super()._land()
        if landed is not None:
            self.items[landed].remove_style_class("landing")

    def _on_entry_key(self, _entry, event) -> bool:
        if event.keyval == Gdk.KEY_Escape:
            self.close()
            return True
        return False

    def search(self, query: str) -> None:
        query = query.strip()
        if not query:
            return
        self._set_status("")
        self.loader.set_busy("search", True)

        def run():
            try:
                places = search_places(query)
                status = "" if places else f"No places called {query}"
            except Exception:
                places, status = [], "Couldn't reach the location search"
            GLib.idle_add(self._show_places, places, status)

        threading.Thread(target=run, daemon=True).start()

    def _set_status(self, text: str) -> None:
        self.status.set_label(text)
        self.status.set_visible(bool(text))

    def _show_places(self, places: list, status: str) -> bool:
        self.loader.set_busy("search", False)
        self._set_status(status)
        found = {}
        for place in places:
            location = {
                "name": place.name,
                "latitude": place.latitude,
                "longitude": place.longitude,
            }
            key = get_location_key(location)
            self.locations[key] = location
            found[key] = place.label
        self._labels.update(found)
        self.set_options(self._order_options(found, self.current), self.current)
        if self.is_open:
            self._arrange()
            self._set_cursor(len(self.items) - 1)
        return False

    def _order_options(self, found: dict, current: str) -> dict:
        # Automatic last, so new results don't push it
        options = {key: label for key, label in found.items() if key != current}
        options[current] = self._labels[current]
        options[AUTO_KEY] = self._labels[AUTO_KEY]
        return options

    def get_location(self, key: str) -> dict:
        return self.locations[key]
