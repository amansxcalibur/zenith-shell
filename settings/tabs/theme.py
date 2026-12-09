from fabric.widgets.box import Box
from fabric.widgets.label import Label
from fabric.widgets.button import Button

from config.info import IS_WAYLAND

from utils.scale import scaled
from utils.cursor import add_hover_cursor
from utils.helpers import get_screen_resolution_gdk

from widgets.glass_preview import GlassPreview

from wm import get_wm

from ..state import state
from ..base import BaseWidget, LayoutBuilder

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # type: ignore


UI_SCALES = (0.85, 0.9, 1.0, 1.1, 1.25, 1.5, 1.75, 2.0)
MIN_SCREEN_SIDE = 720  # px at 100%, the wallpaper picker needs it


def can_wm_blur() -> bool:
    return IS_WAYLAND and get_wm().can_blur


def get_surface_hint(is_glass: bool) -> str:
    if not can_wm_blur():
        return f"{get_wm().label} can't blur, so surfaces stay opaque"
    if is_glass:
        return "The dock, pills and popups are translucent and blur what's behind"
    return "The dock, pills and popups are solid panels in your theme colors"


def get_fitting_scales(saved: float) -> list[float]:
    side = min(get_screen_resolution_gdk())
    return [
        scale
        for scale in UI_SCALES
        if scale <= 1 or scale == saved or side / scale >= MIN_SCREEN_SIDE
    ]


class ThemeTab(BaseWidget):
    def _build_ui(self):
        self.surface_cards: dict[bool, Button] = {}
        self.container = Box(orientation="v", spacing=scaled(25))
        self.container.add(self._create_surface_picker())
        self.container.add(self._create_scale_picker())
        self._mark_selected(can_wm_blur() and bool(state.get(["theme", "glass"])))

    def _create_surface_picker(self) -> Box:
        self.surface_hint = LayoutBuilder.hint()

        cards = Box(
            spacing=scaled(12),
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
        return Box(spacing=scaled(20), children=[heading, cards])

    def _create_surface_card(self, label: str, is_glass: bool) -> Button:
        card = add_hover_cursor(
            Button(
                style_classes="surface-card",
                child=Box(
                    orientation="v",
                    spacing=scaled(6),
                    children=[
                        GlassPreview(is_glass, size=scaled(130)),
                        Label(label=label),
                    ],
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

    def _create_scale_picker(self) -> Gtk.Widget:
        saved = state.get(["ui", "scale"])
        group = Box(spacing=scaled(4), h_align="start")
        scales = get_fitting_scales(saved)
        for index, scale in enumerate(scales):
            button = LayoutBuilder.group_button(
                Label(label=f"{scale:.0%}"),
                lambda button, scale=scale: self._on_scale_picked(button, scale),
                index,
                len(scales),
            )
            if scale == saved:
                button.add_style_class("active")
            group.add(button)
        return LayoutBuilder.section(
            "UI scale",
            [
                LayoutBuilder.hint(
                    "Makes the whole shell smaller or bigger, this window included"
                ),
                group,
            ],
        )

    @staticmethod
    def _on_scale_picked(button: Button, scale: float):
        LayoutBuilder.set_active(button)
        state.update(["ui", "scale"], scale)

    def _mark_selected(self, is_glass: bool):
        self.surface_hint.set_label(get_surface_hint(is_glass))
        for card_is_glass, card in self.surface_cards.items():
            if card_is_glass == is_glass:
                card.add_style_class("checked")
            else:
                card.remove_style_class("checked")
