from fabric.widgets.box import Box
from fabric.widgets.label import Label
from fabric.widgets.button import Button

from config.info import IS_WAYLAND

from utils.cursor import add_hover_cursor

from widgets.glass_preview import GlassPreview

from wm import get_wm

from ..state import state
from ..base import BaseWidget, LayoutBuilder

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # type: ignore


def can_wm_blur() -> bool:
    return IS_WAYLAND and get_wm().can_blur


def get_surface_hint(is_glass: bool) -> str:
    if not can_wm_blur():
        return f"{get_wm().label} can't blur, so surfaces stay opaque."
    if is_glass:
        return "The dock, pills and popups are translucent and blur what's behind."
    return "The dock, pills and popups are solid panels in your theme colors."


class ThemeTab(BaseWidget):
    def _build_ui(self):
        self.surface_cards: dict[bool, Button] = {}
        self.container = Box(orientation="v", spacing=25)
        self.container.add(self._create_surface_picker())
        self._mark_selected(can_wm_blur() and bool(state.get(["theme", "glass"])))

    def _create_surface_picker(self) -> Box:
        self.surface_hint = LayoutBuilder.hint()

        cards = Box(
            spacing=12,
            h_align="end",
            v_align="start",
            children=[
                self._create_surface_card("Opaque", is_glass=False),
                self._create_surface_card("Frosted glass", is_glass=True),
            ],
        )
        cards.set_homogeneous(True)

        heading = LayoutBuilder.section("Surfaces", self.surface_hint)
        heading.set_hexpand(True)
        heading.set_valign(Gtk.Align.START)
        return Box(spacing=20, children=[heading, cards])

    def _create_surface_card(self, label: str, is_glass: bool) -> Button:
        card = add_hover_cursor(
            Button(
                style_classes="surface-card",
                child=Box(
                    orientation="v",
                    spacing=6,
                    children=[GlassPreview(is_glass, size=130), Label(label=label)],
                ),
                on_clicked=lambda _: self._on_surface_picked(is_glass),
            )
        )
        if is_glass and not can_wm_blur():
            card.set_sensitive(False)
        self.surface_cards[is_glass] = card
        return card

    def _on_surface_picked(self, is_glass: bool):
        self._mark_selected(is_glass)
        state.update(["theme", "glass"], is_glass)

    def _mark_selected(self, is_glass: bool):
        self.surface_hint.set_label(get_surface_hint(is_glass))
        for card_is_glass, card in self.surface_cards.items():
            if card_is_glass == is_glass:
                card.add_style_class("checked")
            else:
                card.remove_style_class("checked")
