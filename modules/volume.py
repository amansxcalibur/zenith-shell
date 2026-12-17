from loguru import logger

from fabric.widgets.box import Box
from fabric.widgets.label import Label
from fabric.widgets.button import Button
from fabric.widgets.overlay import Overlay
from fabric.widgets.eventbox import EventBox

import svg

import icons
from icons.icon import Icon

from services.volume_service import MAX_VOLUME, MAX_VOLUME_REASON, VolumeService

from utils.ui_scale import scaled

from widgets.overrides import Svg
from widgets.variable_font_label import VariableIconLabel
from widgets.scales.animated_scale import AnimatedCircularScale
from widgets.scales.material_scale import MaterialScale, ScaleSize

from gi.repository import Gdk  # type: ignore


FULL_VOLUME = 1.0  # 100%; past it the volume is boosted
SNAP_DISTANCE = 0.03  # a drag this close to 100% stops on it


def get_volume_icon(level: float, is_muted: bool) -> Icon:
    if is_muted or level <= 0:
        return icons.material.volume_off
    return icons.material.volume_down if level < 0.5 else icons.material.volume_up


def get_mic_icon(is_muted: bool) -> Icon:
    return icons.material.mic_off if is_muted else icons.material.mic


class BaseMaterial3Scale(MaterialScale):
    def __init__(self, orientation="h", max_value=1.0, **kwargs):
        super().__init__(
            0,
            max_value,
            0,
            size=ScaleSize.LARGE,
            orientation=orientation,
            increments=(0.01, 0.05),
            **kwargs,
        )
        self.add_style_class("vol")  # Shared style class
        self.is_muted = False
        self.ui_updating = False
        self.is_dragging = False
        self.update_from_user = False
        self.volume_service = VolumeService()

        self.connect("change-value", self.set_volume_callback)
        self.connect("button-press-event", self.on_button_press)
        self.connect("button-release-event", self.on_button_release)

    def on_button_press(self, widget, event):
        self.is_dragging = True
        return False

    def on_button_release(self, widget, event):
        self.is_dragging = False
        return False

    def on_value_changed(self, source, new_val, max_val, is_muted):
        if self.is_muted != is_muted:
            logger.debug(f"toggling mute {is_muted}")  # Fixed loguru formatting here
            self.is_muted = is_muted
            self.handle_mute_toggle(is_muted)
        if new_val is not None:
            self.set_icon(self.get_icon(new_val, is_muted))
        self.update_volume(new_val, is_muted)

    def handle_mute_toggle(self, is_muted):
        if is_muted:
            self.remove_style_class("vol")
            self.add_style_class("muted")
        else:
            self.remove_style_class("muted")
            self.add_style_class("vol")

    def update_volume(self, volume, is_muted):
        if volume is not None:
            if volume > 1 and not is_muted:
                self.add_style_class("overflow")
            else:
                self.remove_style_class("overflow")
            if not self.ui_updating:
                self.ui_updating = True
                if self.update_from_user or self.is_dragging:
                    self.set_value(volume)
                else:
                    self.animate_value(volume)
                self.update_from_user = False
                self.ui_updating = False

    def get_icon(self, level: float, is_muted: bool) -> Icon:
        raise NotImplementedError

    def set_volume_callback(self, source, _, value):
        raise NotImplementedError


class VolumeMaterial3(BaseMaterial3Scale):
    def __init__(self, orientation="h", **kwargs):
        super().__init__(
            orientation=orientation,
            stops=[FULL_VOLUME],
            icon=get_volume_icon(*VolumeService().get_current_volume()),
            **kwargs,
        )
        self.volume_service.connect("speaker-volume-changed", self.on_value_changed)
        self.boostable = self.max_value > FULL_VOLUME

    def get_icon(self, level: float, is_muted: bool) -> Icon:
        return get_volume_icon(level, is_muted)

    def set_volume_callback(self, source, _, value):
        self.update_from_user = True
        if self.boostable and abs(value - FULL_VOLUME) < SNAP_DISTANCE:
            self.set_value(FULL_VOLUME)
            self.volume_service.set_volume(FULL_VOLUME)
            return True  # keep GTK from moving it on to the pointer
        self.volume_service.set_volume(value)
        return False


class MicMaterial3(BaseMaterial3Scale):
    def __init__(self, orientation="h", **kwargs):
        _, is_muted = VolumeService().get_mic_status()
        super().__init__(orientation=orientation, icon=get_mic_icon(is_muted), **kwargs)
        self.volume_service.connect("mic-volume-changed", self.on_value_changed)

    def get_icon(self, level: float, is_muted: bool) -> Icon:
        return get_mic_icon(is_muted)

    def set_volume_callback(self, source, _, value):
        self.update_from_user = True
        self.volume_service.set_mic_volume(value)


class BaseAudioSmall(Box):
    def __init__(self, name, bar_name, **kwargs):
        super().__init__(name=name, **kwargs)
        self.progress_bar = AnimatedCircularScale(
            name=bar_name,
            size=scaled(28),
            line_width=scaled(2),
            start_angle=-90,
            end_angle=270,
        )
        self.scroll_accumulator = 0.0

        # child classes will initialize self.vol_label
        self.vol_label = None

        self.volume_service = VolumeService()
        self.hide_timer = None
        self.hover_counter = 0
        self.vol_popup_label = Label(name="control-scale-label", label="--")

    def _setup_event_box(self, button_name):
        self.vol_button = Button(
            name=button_name, on_clicked=self.toggle_mute_callback, child=self.vol_label
        )
        self.event_box = EventBox(
            name="eventer",
            v_expand=True,
            h_expand=True,
            events=["scroll", "smooth-scroll"],
            child=Overlay(child=self.progress_bar, overlays=self.vol_button),
        )
        self.event_box.connect("scroll-event", self.on_scroll)
        self.add(self.event_box)

    def on_scroll(self, _, event):
        success, _delta_x, delta_y = event.get_scroll_deltas()
        DELTA = 0.05

        if success:
            self.scroll_accumulator += delta_y
            THRESHOLD = 1.0

            if self.scroll_accumulator >= THRESHOLD:
                curr_vol = self.get_current_level()
                self.set_level_callback(curr_vol - DELTA)
                self.scroll_accumulator = 0.0

            elif self.scroll_accumulator <= -THRESHOLD:
                curr_vol = self.get_current_level()
                self.set_level_callback(curr_vol + DELTA)
                self.scroll_accumulator = 0.0
        else:
            curr_vol = self.get_current_level()
            match event.direction:
                case Gdk.ScrollDirection.UP:
                    self.set_level_callback(curr_vol + DELTA)
                case Gdk.ScrollDirection.DOWN:
                    self.set_level_callback(curr_vol - DELTA)
        return True

    def update_volume(self, source, new_val, max_val, is_muted):
        if new_val is None:
            return

        self.progress_bar.animate_value(new_val)
        if is_muted:
            self.progress_bar.add_style_class("muted")
            self.vol_label.add_style_class("muted")
            self.set_muted_icon()
        else:
            self.progress_bar.remove_style_class("muted")
            self.vol_label.remove_style_class("muted")
            self.set_unmuted_icon()

    # to be implemented by child
    def toggle_mute_callback(self, event):
        raise NotImplementedError

    def get_current_level(self):
        raise NotImplementedError

    def set_level_callback(self, val):
        raise NotImplementedError

    def set_muted_icon(self):
        raise NotImplementedError

    def set_unmuted_icon(self):
        raise NotImplementedError


class VolumeSmall(BaseAudioSmall):
    def __init__(self, **kwargs):
        super().__init__(name="button-bar-vol", bar_name="button-volume", **kwargs)
        self.vol_label = Svg(name="vol-label", svg_string=svg.volume_modern)
        self._setup_event_box("vol-button")
        self.volume_service.connect("speaker-volume-changed", self.update_volume)

    def update_volume(self, source, new_val, max_val, is_muted):
        super().update_volume(source, new_val, max_val, is_muted)
        # scrolling stops there; say why
        at_limit = new_val is not None and new_val >= MAX_VOLUME - 0.005
        self.vol_button.set_tooltip_text(MAX_VOLUME_REASON if at_limit else None)

    def toggle_mute_callback(self, event):
        self.volume_service.toggle_mute()

    def get_current_level(self):
        return self.volume_service.get_current_volume()[0]

    def set_level_callback(self, val):
        self.volume_service.set_volume(val)

    def set_muted_icon(self):
        self.vol_label.set_from_string(svg.volume_mute_modern)

    def set_unmuted_icon(self):
        self.vol_label.set_from_string(svg.volume_modern)


class MicSmall(BaseAudioSmall):
    def __init__(self, **kwargs):
        super().__init__(name="button-bar-mic", bar_name="button-mic", **kwargs)
        self.vol_label = VariableIconLabel(
            name="mic-label", icon_text=icons.material.mic.symbol()
        )
        self._setup_event_box("mic-button")
        self.volume_service.connect("mic-volume-changed", self.update_volume)

        # a red dot while an app records, named in the tooltip
        self.in_use_dot = Box(name="mic-in-use-dot", h_align="end", v_align="start")
        self.in_use_dot.set_no_show_all(True)
        overlay = self.event_box.get_child()
        overlay.add_overlay(self.in_use_dot)
        overlay.set_overlay_pass_through(self.in_use_dot, True)
        self.volume_service.connect(
            "mic-users-changed", lambda _s, users: self.show_users(users)
        )
        self.show_users(self.volume_service.get_mic_users())

    def show_users(self, users) -> None:
        self.in_use_dot.set_visible(bool(users))
        names = ", ".join(dict.fromkeys(user.app for user in users))
        self.vol_button.set_tooltip_text(f"Mic in use by {names}" if users else None)

    def toggle_mute_callback(self, event):
        self.volume_service.toggle_mic_mute()

    def get_current_level(self):
        return self.volume_service.get_mic_status()[0]

    def set_level_callback(self, val):
        self.volume_service.set_mic_volume(val)

    def set_muted_icon(self):
        self.vol_label.set_icon(icons.material.mic_off.symbol())

    def set_unmuted_icon(self):
        self.vol_label.set_icon(icons.material.mic.symbol())
