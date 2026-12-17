from fabric.widgets.box import Box
from fabric.widgets.revealer import Revealer
from fabric.widgets.eventbox import EventBox

from icons.icon import Icon

from config.config import config

from modules.audio_panel import AudioPanel
from modules.volume import (
    VolumeSmall,
    VolumeMaterial3,
    MicSmall,
    MicMaterial3,
    get_mic_icon,
    get_volume_icon,
)
from modules.brightness import (
    BACKLIGHT_SUPPORTED,
    BrightnessSmall,
    BrightnessMaterial3,
    get_brightness_icon,
)

from services.brightness_service import BrightnessService
from services.volume_service import (
    MAX_MIC_VOLUME,
    MAX_VOLUME,
    MAX_VOLUME_REASON,
    VolumeService,
)

from utils.ui_scale import scaled

from widgets.popup_window import SharedPopupWindow
from widgets.scales.level_indicator import LevelIndicator

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # type: ignore


class AutoHideRevealer:
    def __init__(self, revealer, timeout=1000):
        self.revealer = revealer
        self.timeout = timeout
        self.hover_counter = 0
        self.hide_timer = None

    def reveal(self):
        self.hover_counter += 1
        if self.hide_timer:
            GLib.source_remove(self.hide_timer)
            self.hide_timer = None
        self.revealer.set_reveal_child(True)
        self._schedule_hide()

    def _schedule_hide(self):
        if self.hover_counter > 0:
            self.hover_counter -= 1
        if self.hover_counter == 0:
            if self.hide_timer:
                GLib.source_remove(self.hide_timer)
            self.hide_timer = GLib.timeout_add(self.timeout, self._hide)

    def _hide(self):
        self.revealer.set_reveal_child(False)
        self.hide_timer = None
        return False


class IndicatorRevealer(AutoHideRevealer):
    def __init__(self, max_level: float = 1.0):
        self.indicator = LevelIndicator(max_level, is_vertical=config.VERTICAL)
        super().__init__(
            Revealer(
                transition_duration=250,
                transition_type="slide-down",
                child=self.indicator,
                child_revealed=False,
            )
        )

    def show_level(self, level: float, icon: Icon, is_muted: bool = False):
        self.indicator.set_level(level, icon, is_muted)
        self.reveal()


class ControlsManager:
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._init_controls()
        return cls._instance

    def _init_controls(self):
        self.volume_manager = VolumeManager()
        self.brightness_manager = BrightnessManager()
        self._init_controls_box()

    def _init_controls_box(self):
        self.popup_scale_vol = self.volume_manager.mui_scale
        self.popup_scale_brightness = BrightnessMaterial3(
            device="intel_backlight",
            service_instance=self.brightness_manager.service,
            orientation="v",
        )
        self.popup_scale_mic = self.volume_manager.mui_mic_scale
        self.vol_brightness_container = Box(
            name="vol-brightness-container",
            orientation="h",
            children=[
                self.volume_manager.mic_small,
                self.volume_manager.vol_small,
                self.brightness_manager.brightness_small,
            ],
        )
        self.vol_brightness_box = EventBox(child=self.vol_brightness_container)

        self.popup_win = SharedPopupWindow()
        self.popup_win.add_child(
            pointing_widget=self.vol_brightness_box,
            child=self._build_popup(),
        )

    def _build_popup(self) -> Box:
        volume_service = self.volume_manager.service

        def set_shown(widget, shown):
            widget.set_no_show_all(not shown)
            widget.set_visible(shown)

        volume_service.connect(
            "mic-available-changed",
            lambda _s, ok: set_shown(self.popup_scale_mic, ok),
        )
        set_shown(self.popup_scale_mic, volume_service.is_mic_available())
        set_shown(self.popup_scale_brightness, BACKLIGHT_SUPPORTED)

        return Box(
            name="control-scales-container",
            spacing=scaled(12),
            children=[
                Box(
                    name="control-scales",
                    spacing=scaled(10),  # room for the handles
                    # an open device list shouldn't stretch the scales
                    v_align="start",
                    homogeneous=True,
                    children=[
                        self.popup_scale_mic,
                        self.popup_scale_vol,
                        self.popup_scale_brightness,
                    ],
                ),
                Box(name="control-divider"),
                AudioPanel(volume_service),
            ],
        )

    # getters
    def get_controls_box(self, vertical: bool = False):
        self.vol_brightness_container.set_orientation(
            Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL
        )
        return self.vol_brightness_box

    def get_volume_small(self):
        return self.volume_manager.vol_small

    def get_volume_revealer(self):
        return self.volume_manager.volume_revealer.revealer

    def get_mic_revealer(self):
        return self.volume_manager.mic_revealer.revealer

    def get_brightness_small(self):
        return self.brightness_manager.brightness_small

    def get_brightness_scale_mui(self):
        return self.brightness_manager.brightness_scale_mui

    def get_brightness_revealer(self):
        return self.brightness_manager.brightness_revealer.revealer


class BrightnessManager:
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._init_manager()
        return cls._instance

    def _init_manager(self):
        self.service = BrightnessService()
        self._init_widgets()
        self._connect_signals()

    def _init_widgets(self):
        self.brightness_revealer = IndicatorRevealer()

        self.brightness_scale_mui = BrightnessMaterial3(
            device="intel_backlight", service_instance=self.service
        )

        self.brightness_small = BrightnessSmall(
            device="intel_backlight", service_instance=self.service
        )

    def _connect_signals(self):
        self.service.connect("value-changed", self._on_brightness_changed)

    def _on_brightness_changed(self, source, new_val, max_val):
        if max_val > 0:
            level = new_val / max_val
            self.brightness_revealer.show_level(level, get_brightness_icon(level))

    def set_brightness(self):
        self.brightness_small.init_brightness()
        self.brightness_scale_mui.init_brightness()


class VolumeManager:
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._init_manager()
        return cls._instance

    def _init_manager(self):
        self.service = VolumeService()
        self._init_widgets()
        self._connect_signals()

    def _init_widgets(self):
        self.mui_scale = VolumeMaterial3(max_value=MAX_VOLUME, orientation="v")
        # says why it stops there, once it does
        self.mui_scale.connect(
            "value-changed",
            lambda s: s.set_tooltip_text(
                MAX_VOLUME_REASON if s.get_value() >= MAX_VOLUME - 0.005 else None
            ),
        )
        self.mui_mic_scale = MicMaterial3(max_value=MAX_MIC_VOLUME, orientation="v")

        self.volume_revealer = IndicatorRevealer(MAX_VOLUME)
        self.mic_revealer = IndicatorRevealer(MAX_MIC_VOLUME)

        self.vol_small = VolumeSmall()
        self.mic_small = MicSmall()

    def _connect_signals(self):
        self.service.connect("speaker-volume-changed", self._on_volume_changed)
        self.service.connect("mic-volume-changed", self._on_mic_volume_changed)

    def _on_volume_changed(self, _source, level, _max_level, is_muted):
        self.volume_revealer.show_level(
            level, get_volume_icon(level, is_muted), is_muted
        )

    def _on_mic_volume_changed(self, _source, level, _max_level, is_muted):
        self.mic_revealer.show_level(level, get_mic_icon(is_muted), is_muted)
