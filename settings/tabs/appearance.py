from collections.abc import Callable, Sequence

from fabric.widgets.box import Box
from fabric.widgets.label import Label
from fabric.widgets.button import Button

from config.info import IS_WAYLAND

from utils.ui_scale import UI_SCALE, FONT_SCALE, scaled
from utils.cursor import add_hover_cursor
from utils.helpers import get_screen_resolution_gdk

from widgets.glass_preview import GlassPreview
from widgets.scales.step_scale import StepScale

from wm import get_wm

from ..state import state
from ..scale_preview import ScalePreview
from ..workspace_preview import WorkspacePreview
from ..base import BaseWidget, LayoutBuilder

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # type: ignore


UI_SCALES = (0.85, 0.9, 1.0, 1.1, 1.25, 1.5, 1.75, 2.0)
FONT_SCALES = (0.8, 0.9, 1.0, 1.1)
MIN_SCREEN_SIDE = 720  # px at 100%, the wallpaper picker needs it


def can_wm_blur() -> bool:
    return IS_WAYLAND and get_wm().can_blur


def get_surface_hint(is_glass: bool) -> str:
    if not can_wm_blur():
        return f"{get_wm().label} can't blur, so surfaces stay opaque"
    if is_glass:
        return "The dock, pills and popups are translucent and blur what's behind"
    return "The dock, pills and popups are solid panels in your theme colors"


def get_fitting_scales() -> list[float]:
    side = min(get_screen_resolution_gdk())
    return [
        scale for scale in UI_SCALES if scale <= 1 or side / scale >= MIN_SCREEN_SIDE
    ]


class AppearanceTab(BaseWidget):
    def _build_ui(self):
        is_glass = can_wm_blur() and bool(state.get(["theme", "glass"]))
        self.surface_cards: dict[bool, Button] = {}
        self.scale_preview = ScalePreview(is_glass)
        # the preview is as wide as the surface cards
        self.pictures = Gtk.SizeGroup.new(Gtk.SizeGroupMode.HORIZONTAL)
        self.pictures.add_widget(self.scale_preview)
        self.container = Box(orientation="v", spacing=scaled(25))
        self.container.add(self._create_surface_picker())
        self.container.add(self._create_scale_section())
        self.workspace_preview = None
        if get_wm().can_show_workspace_apps:
            self.container.add(self._create_workspaces_section())
        self._mark_selected(is_glass)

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
        self.pictures.add_widget(cards)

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
        self.scale_preview.set_glass(is_glass)
        if self.workspace_preview:
            self.workspace_preview.set_glass(is_glass)
        state.update(["theme", "glass"], is_glass)

    def _create_scale_section(self) -> Box:
        preview = self.scale_preview
        rows = [
            self._create_step_scale(
                "Interface",
                "scale",
                UI_SCALE,
                get_fitting_scales(),
                preview.set_ui_scale,
            ),
            self._create_step_scale(
                "Text and icons",
                "font_scale",
                FONT_SCALE,
                FONT_SCALES,
                preview.set_font_scale,
            ),
        ]
        rows = LayoutBuilder.settings_list(
            rows,
            lambda row: Box(
                style_classes=["settings-item", "settings-row"], children=row
            ),
        )
        controls = LayoutBuilder.section(
            "Scale",
            Box(
                orientation="v",
                spacing=scaled(12),
                children=[LayoutBuilder.hint("Save and restart to apply"), rows],
            ),
        )
        controls.set_hexpand(True)
        return Box(spacing=scaled(20), children=[controls, preview])

    def _create_workspaces_section(self) -> Box:
        show_icons = bool(state.get(["bar", "workspace_icons"]))
        self.workspace_preview = WorkspacePreview(
            can_wm_blur() and bool(state.get(["theme", "glass"])), show_icons
        )

        icons_switch = Gtk.Switch(name="matugen-switcher", active=show_icons)
        icons_switch.set_valign(Gtk.Align.CENTER)
        icons_switch.connect("notify::active", self._on_workspace_icons_toggled)

        rows = LayoutBuilder.settings_list(
            [
                LayoutBuilder.row("App icons", icons_switch),
            ],
            lambda row: row,
        )
        controls = LayoutBuilder.section("Workspaces", rows)
        controls.set_hexpand(True)

        self.pictures.add_widget(self.workspace_preview)
        return Box(spacing=scaled(20), children=[controls, self.workspace_preview])

    def _on_workspace_icons_toggled(self, switch, _pspec):
        active = switch.get_active()
        self.workspace_preview.set_show_icons(active)
        state.update(["bar", "workspace_icons"], active)

    def _create_step_scale(
        self,
        title: str,
        key: str,
        current: float,
        scales: Sequence[float],
        show_in_preview: Callable[[float], None],
    ) -> StepScale:
        def on_picked(scale: float):
            state.update(["ui", key], scale)
            show_in_preview(scale)

        return StepScale(
            title,
            sorted({*scales, current}),
            current,
            on_picked,
            default=1.0,
            format_value="{:.0%}".format,
        )

    def _mark_selected(self, is_glass: bool):
        self.surface_hint.set_label(get_surface_hint(is_glass))
        for card_is_glass, card in self.surface_cards.items():
            if card_is_glass == is_glass:
                card.add_style_class("checked")
            else:
                card.remove_style_class("checked")
