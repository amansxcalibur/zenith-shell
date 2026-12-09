from fabric.widgets.box import Box
from fabric.widgets.label import Label
from fabric.widgets.stack import Stack
from fabric.widgets.button import Button
from fabric.widgets.revealer import Revealer
from fabric.widgets.centerbox import CenterBox

import icons

from config.config import config
from config.info import IS_WAYLAND

from modules.network import Network
from modules.agenda import AgendaApp
from modules.tile import TileSpecial
from modules.bluetooth import Bluetooth
from modules.weather import WeatherPill
from modules.wavy_clock import WavyClock
from modules.toggle_tiles import ToggleTiles
from modules.player_mini import PlayerContainerMini

from utils.helpers import open_settings
from utils.scale import scaled, scale_css
from utils.cursor import add_hover_cursor

from widgets.glass_well import cut_out_of_well
from widgets.popup_window import PopSlot, FlyingOverlay
from widgets.variable_font_label import Font, VariableFontLabel, VariableIconLabel

from wm import glass_mode


class Dashboard(Box):
    def __init__(self, controls, **kwargs):
        super().__init__(
            name="dashboard",
            visible=True,
            all_visible=True,
            **kwargs,
        )
        self.flying_overlay = FlyingOverlay()
        self.wifi = Network()
        self.bluetooth = Bluetooth()
        self.mini_player = PlayerContainerMini()
        self.mini_player_tile = TileSpecial(
            props=self.mini_player, mini_props=self.mini_player.get_mini_view()
        )

        self.controls = controls
        self.brightness_revealer_mui = self.controls.get_brightness_slider_mui()
        self.brightness_revealer_mui.add_style_class("dashboard")

        self.wavy_clock = Box(
            orientation="v",
            h_expand=True,
            v_expand=True,
            h_align="fill",
            v_align="center",
            children=WavyClock(size=(-1, scaled(160))),
        )
        self.weather_pill = Box(
            orientation="v",
            h_expand=True,
            v_expand=True,
            h_align="fill",
            v_align="center",
            style=scale_css("padding:8px"),
            children=WeatherPill(size=(-1, scaled(160))),
        )
        self.widget_stack = Stack(
            name="widget-stack",
            transition_type="crossfade",
            transition_duration=100,
            style_classes="" if not config.VERTICAL else "vertical",
            children=(
                [
                    self.wavy_clock,
                    self.weather_pill,
                ]
            ),
        )
        self.widget_stack_paginator_box = Box(name="widget_stack_paginator")
        self.dots = []
        widget_list = self.widget_stack.get_children()

        for i, _ in enumerate(widget_list):
            dot = Button(
                name=f"dot-{i}",
                style_classes=["stack-dot"],
                on_clicked=lambda *_, idx=i: self.jump_to_widget(idx),
            )
            self.widget_stack_paginator_box.add(dot)
            self.dots.append(dot)

        self.update_dots()

        self.top_tile_row = Box(
            spacing=scaled(3),
            children=[
                PopSlot(self.wifi, overlay=self.flying_overlay),
                PopSlot(self.bluetooth, overlay=self.flying_overlay),
                self.mini_player_tile,
            ],
        )
        self.toggle_tiles = ToggleTiles(top_row=self.top_tile_row)

        agenda = AgendaApp(on_choosing_image=self.set_choosing_image)
        agenda_container = Box(
            name="agenda-app-container",
            orientation="v",
            v_expand=True,
            spacing=scaled(3),
            children=[
                Label(
                    label="SOSS Agenda",
                    style=scale_css(
                        "color:var(--foreground); margin-bottom:3px; font-family: Roboto Flex"
                    ),
                ),
                agenda,
            ],
        )
        if glass_mode():
            # the cards show the pill's glass, cut out of the box's pane
            cut_out_of_well(
                agenda_container,
                agenda.cards,
                color="glass-pane",
                clip=agenda.scrolled_clipper,
            )

        self.notification_container = Revealer(
            transition_duration=250,
            transition_type="slide-down",
            h_expand=True,
            child=Box(
                h_expand=True,
                v_expand=True,
                spacing=scaled(3),
                children=[
                    agenda_container,
                    Box(
                        orientation="v",
                        h_expand=True,
                        v_expand=True,
                        children=[
                            Box(
                                h_align="end",
                                spacing=scaled(6),
                                children=[
                                    add_hover_cursor(
                                        Button(
                                            tooltip_text="Edit toggles",
                                            child=VariableIconLabel(
                                                icon_text=icons.material.edit_tiles.symbol(),
                                                style=scale_css(
                                                    "font-size:28px; color:var(--foreground)"
                                                ),
                                            ),
                                            on_clicked=self.start_tile_editing,
                                        )
                                    ),
                                    add_hover_cursor(
                                        Button(
                                            child=VariableIconLabel(
                                                icon_text=icons.material.settings.symbol(),
                                                style=scale_css(
                                                    "font-size:28px; color:var(--foreground);"
                                                ),
                                            ),
                                            on_clicked=open_settings,
                                        )
                                    ),
                                ],
                            ),
                            add_hover_cursor(
                                widget=Button(
                                    v_expand=True,
                                    h_expand=True,
                                    child=self.widget_stack,
                                    on_clicked=lambda *_: self.cycle_widgets(),
                                )
                            ),
                            Box(
                                h_align="center",
                                children=self.widget_stack_paginator_box,
                            ),
                        ],
                    ),
                ],
            ),
            child_revealed=True,
        )
        self.main_view = Box(
            orientation="v",
            spacing=scaled(8),
            children=[
                Box(
                    orientation="h",
                    # or the stack clips the handle's top on redraw
                    style=scale_css("margin-top: 3px"),
                    children=[
                        CenterBox(
                            style_classes="scale-icon-container",
                            center_children=VariableIconLabel(
                                style_classes="scale-icon",
                                FILL=0,
                                icon_text=icons.material.brightness.symbol(),
                            ),
                        ),
                        self.brightness_revealer_mui,
                    ],
                ),
                Box(children=self.toggle_tiles),
                Box(
                    children=[
                        self.notification_container,
                    ]
                ),
            ],
        )
        self.image_picker_indicator = Box(
            style=scale_css("padding: 7px 17px; color: var(--foreground)"),
            spacing=scaled(8),
            children=[
                VariableIconLabel(icon_text=icons.material.wallpaper.symbol()),
                VariableFontLabel(
                    font_family=Font.GOOGLE_SANS_FLEX,
                    text="Choosing Agenda Image...",
                ),
            ],
        )
        self.view_stack = Stack(
            transition_type="crossfade",
            transition_duration=150,
            children=[
                self.main_view,
                self.image_picker_indicator,
                self.toggle_tiles.editor,
            ],
            interpolate_size=True,
        )
        self.view_stack.set_homogeneous(False)
        self.toggle_tiles.editor.connect("done", lambda *_: self.stop_tile_editing())
        # outside the stack, or it clips the dots
        self.children = self.toggle_tiles.add_page_dots_over(self.view_stack)

        self.connect("unmap", lambda *_: self.close_all())

    def set_choosing_image(self, is_choosing: bool):
        if IS_WAYLAND:
            self.view_stack.set_visible_child(
                self.image_picker_indicator if is_choosing else self.main_view
            )

    def start_tile_editing(self, *_):
        allocation = self.main_view.get_allocation()
        self.toggle_tiles.editor.set_size_request(allocation.width, allocation.height)
        _, tiles_y = self.toggle_tiles.translate_coordinates(self.main_view, 0, 0)
        self.toggle_tiles.editor.place_tiles_at(tiles_y)
        self.toggle_tiles.start_editing()
        self.view_stack.set_visible_child(self.toggle_tiles.editor)

    def stop_tile_editing(self):
        self.view_stack.set_visible_child(self.main_view)

    def close_all(self):
        self.notification_container.set_reveal_child(True)
        self.stop_tile_editing()
        self.toggle_tiles.close()
        for elem in self.top_tile_row.get_children():
            if hasattr(elem, "close"):
                elem.close()

    def update_dots(self):
        current_widget = self.widget_stack.get_visible_child()
        widget_list = self.widget_stack.get_children()
        current_index = widget_list.index(current_widget)

        for i, dot in enumerate(self.dots):
            if i == current_index:
                dot.add_style_class("active")
            else:
                dot.remove_style_class("active")

    def cycle_widgets(self, forward=True):
        if not self.widget_stack:
            return

        widget_list = self.widget_stack.get_children()

        current_widget = self.widget_stack.get_visible_child()
        current_index = widget_list.index(current_widget)

        next_index = (current_index + (1 if forward else -1)) % len(widget_list)
        next_widget = widget_list[next_index]
        self.widget_stack.set_visible_child(next_widget)
        self.update_dots()

    def jump_to_widget(self, index):
        widget_list = self.widget_stack.get_children()
        if 0 <= index < len(widget_list):
            self.widget_stack.set_visible_child(widget_list[index])
            self.update_dots()
