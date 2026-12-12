from fabric.widgets.box import Box
from fabric.widgets.label import Label
from fabric.widgets.button import Button
from fabric.widgets.revealer import Revealer
from fabric.widgets.eventbox import EventBox

import icons

from config import namespaces
from config.info import IS_WAYLAND
from config.config import DEFAULTS, config

from modules.controls import ControlsManager

from services.game_mode import GameModeService
from services.update_check import UpdateChecker
from services.metrics import (
    MetricsProvider,
    is_battery_low,
    is_battery_critical,
)

from utils.ui_scale import scaled, fit_chars, scale_css
from utils.colors import bind_glass, bind_theme
from utils.helpers import (
    keep_window,
    set_style_class,
    get_absolute_wayland_widget_position,
)

from widgets.variable_font_label import VariableIconLabel

if IS_WAYLAND:
    from gi.repository import GtkLayerShell  # type: ignore
    from fabric.widgets.wayland import WaylandWindow as Window
else:
    from widgets.overrides import PatchedX11Window as Window

from gi.repository import Gdk, GLib  # type: ignore


class Banner(Revealer):
    WIDTH = scaled(400)
    MESSAGE_MAX_CHARS = fit_chars(44)
    MESSAGE_MAX_LINES = 2
    ICON_CHIP = scaled(48)

    def __init__(self, icon, actions=(), can_close: bool = True, **kwargs):
        super().__init__(
            name="notification-revealer",
            style=scale_css("padding-top:6px"),
            transition_duration=250,
            transition_type="slide-down",
            child_revealed=False,
            style_classes="vertical" if config.VERTICAL else "horizontal",
            **kwargs,
        )
        self.headline = Label(
            name="banner-headline", h_align="start", ellipsization="end"
        )
        self.message = Label(
            name="banner-message",
            h_align="start",
            line_wrap="word",  # word-char splits zenith-shell at its hyphen
            ellipsization="end",
            max_chars_width=self.MESSAGE_MAX_CHARS,
        )
        self.message.set_xalign(0)
        self.message.set_lines(self.MESSAGE_MAX_LINES)
        self.message.set_no_show_all(True)

        self.icon_chip = Box(
            name="banner-icon",
            v_align="start",
            children=VariableIconLabel(icon_text=icon.symbol(), h_expand=True),
        )
        self.icon_chip.set_size_request(self.ICON_CHIP, self.ICON_CHIP)

        row = Box(
            spacing=scaled(12),
            children=[
                self.icon_chip,
                Box(
                    orientation="v",
                    v_align="center",
                    h_expand=True,
                    children=[self.headline, self.message],
                ),
            ],
        )
        if can_close:
            row.add(
                Button(
                    name="close-button-small",
                    v_align="start",
                    child=VariableIconLabel(
                        name="close-label-small",
                        icon_text=icons.material.close.symbol(),
                    ),
                    tooltip_text="Close",
                    on_clicked=lambda *_: self.close(),
                )
            )

        content = Box(orientation="v", h_expand=True, children=row)
        if actions:
            content.add(
                Box(
                    spacing=scaled(4),
                    style=scale_css("margin-top: 10px;"),
                    children=[
                        Button(
                            style_classes="action-button",
                            h_expand=True,
                            label=label,
                            on_clicked=lambda *_, callback=callback: callback(),
                        )
                        for label, callback in actions
                    ],
                )
            )

        self.card = Box(
            name="notification-box",
            style_classes=[
                "banner",
                "vertical" if config.VERTICAL else "horizontal",
            ],
            children=content,
        )
        self.card.set_size_request(self.WIDTH, -1)
        clickable = EventBox(events="button-press", child=self.card)
        clickable.connect("button-press-event", lambda *_: self.close())
        self.children = clickable

    def announce(self, headline: str, message: str = "") -> None:
        self.headline.set_markup(headline)
        self.message.set_markup(message)
        self.message.set_visible(bool(message))
        self.set_reveal_child(True)

    def set_critical(self, is_critical: bool) -> None:
        for widget in (self.card, self.icon_chip):
            set_style_class(widget, "critical", is_critical)

    def close(self) -> None:
        self.set_reveal_child(False)


class LowBatteryBanner(Banner):
    def __init__(self):
        super().__init__(icons.material.battery_alert)
        self.level = None
        self.dismissed_level = None
        MetricsProvider().connect("battery-changed", self.check_low_bat)

    def check_low_bat(self, _source, battery_percent: float, is_charging: bool):
        percent = round(battery_percent)
        if is_battery_critical(battery_percent, is_charging):
            self.level = "critical"
        elif is_battery_low(battery_percent, is_charging):
            self.level = "low"
        else:
            self.level = self.dismissed_level = None
            super().close()
            return

        if self.dismissed_level == "critical" or self.dismissed_level == self.level:
            return
        if config.get("battery.warning"):
            message = (
                config.get(f"battery.{self.level}.message")
                or DEFAULTS["battery"][self.level]["message"]
            )
            self.set_critical(self.level == "critical")
            self.announce(
                f"Battery {self.level} · {percent}%", GLib.markup_escape_text(message)
            )

    def close(self) -> None:
        super().close()
        self.dismissed_level = self.level


class UpdateBanner(Banner):
    def __init__(self):
        super().__init__(
            icons.material.update,
            actions=(
                ("Dismiss", lambda: self.dismiss()),
                ("Remind me later", lambda: self.close()),
            ),
        )
        self.checker = UpdateChecker()
        self.checker.connect(
            "update-available",
            lambda _, title: self.announce(
                "Update available",
                f"{GLib.markup_escape_text(title)}\n"
                "Run <b>zenith-shell setup update</b> to get it",
            ),
        )

    def dismiss(self) -> None:
        self.checker.dismiss()
        self.close()


class GameModeBanner(Banner):
    SHOWN_MS = 2500
    REMINDER_DELAY_MS = 1500

    def __init__(self):
        super().__init__(icons.material.sports_esports, can_close=False)
        self._hide_id = 0
        GameModeService().connect("changed", lambda _, is_on: self.on_changed(is_on))
        if GameModeService().is_enabled:
            GLib.timeout_add(self.REMINDER_DELAY_MS, self.remind)

    def remind(self) -> bool:
        self.show_for_a_bit("Game mode still on", "Left on from last time")
        return False

    def on_changed(self, is_enabled: bool):
        if is_enabled:
            self.show_for_a_bit("Game mode on", "Eye candy is off")
        else:
            self.show_for_a_bit("Game mode off", "Your usual look is back")

    def show_for_a_bit(self, headline: str, message: str):
        self.announce(headline, message)
        if self._hide_id:
            GLib.source_remove(self._hide_id)
        self._hide_id = GLib.timeout_add(self.SHOWN_MS, self.hide)

    def hide(self) -> bool:
        self._hide_id = 0
        self.close()
        return False


class TransientWindow(Window):
    MARGIN = scaled(14)

    def __init__(self, shell_window=None, **kwargs):
        # the OSD hangs off this window
        self._shell_window = shell_window
        if IS_WAYLAND:
            super().__init__(
                name="notification-popup",
                title=namespaces.OSD,
                layer="overlay",
                keyboard_mode="none",
                anchor="top left",
                exclusivity="none",
                margin=(0, 0, 0, 0),
                visible=False,
                **kwargs,
            )
            GtkLayerShell.set_exclusive_zone(self, -1)
        else:
            super().__init__(
                name="notification-popup",
                layer="top",
                geometry="top",
                type_hint="notification",
                visible=False,
                **kwargs,
            )
            # never take focus, or the WM hands it over on every map and the pill loses keys
            self.set_accept_focus(False)
            self.set_focus_on_map(False)
            # disconnect the X11Window geometry enforcement hook
            if self._size_allocate_hook:
                self.handler_disconnect(self._size_allocate_hook)
                self._size_allocate_hook = None

        bind_theme(self)
        bind_glass(self)

        self.connect("delete-event", lambda *_: keep_window(self))

        self.controls = ControlsManager()

        self.revealers = [
            LowBatteryBanner(),
            UpdateBanner(),
            GameModeBanner(),
            self.controls.get_volume_revealer(),
            self.controls.get_brightness_revealer(),
            self.controls.get_mic_revealer(),
        ]

        for revealer in self.revealers:
            revealer.connect("notify::reveal-child", self._on_reveal_intent)
            revealer.connect("notify::child-revealed", self._on_reveal_finished)

        # follow the pill as it resizes or gets dragged, and our own size
        self.connect("size-allocate", lambda *_: self._follow_shell_position())
        if shell_window is not None:
            shell_window.connect(
                "size-allocate", lambda *_: self._follow_shell_position()
            )
            shell_window.connect("on-drag", lambda *_: self._follow_shell_position())

        self.children = Box(
            orientation="v",
            style="min-height:1px",
            children=[
                *self.revealers,
            ],
        )

    # reveal before revealer animation
    def _on_reveal_intent(self, revealer, _):
        if revealer.get_reveal_child():
            if not self.get_visible():
                self._follow_shell_monitor()
            self.set_visible(True)
            self._follow_shell_position()

    def _follow_shell_monitor(self):
        if not IS_WAYLAND or self._shell_window is None:
            return
        win = self._shell_window.get_window()
        if win is None:
            return
        monitor = Gdk.Display.get_default().get_monitor_at_window(win)
        if monitor is not None:
            # fabric's `monitor` property is an int and drops a Gdk.Monitor
            GtkLayerShell.set_monitor(self, monitor)

    def _follow_shell_position(self):
        pill = self._shell_window
        if pill is None or not self.get_visible():
            return
        pill_alloc = pill.get_allocation()
        own_w, own_h = self.get_allocated_width(), self.get_allocated_height()
        at_bottom = config.get("top_pill.POSITION.y") == "bottom"

        win = pill.get_window()
        if win is None:
            return
        geo = Gdk.Display.get_default().get_monitor_at_window(win).get_geometry()

        if IS_WAYLAND:
            ok, pill_x, pill_y = get_absolute_wayland_widget_position(pill)
            if not ok:
                return
            pill_x, pill_y = pill_x - geo.x, pill_y - geo.y
            min_x, min_y = 0, 0
        else:
            pill_x, pill_y = pill.get_position()
            min_x, min_y = geo.x, geo.y

        # keep it on screen when the pill hugs a side
        x = pill_x + (pill_alloc.width - own_w) // 2
        x = max(min_x + self.MARGIN, min(x, min_x + geo.width - own_w - self.MARGIN))
        y = pill_y - own_h if at_bottom else pill_y + pill_alloc.height
        y = max(min_y, y)

        if IS_WAYLAND:
            if GtkLayerShell.get_margin(self, GtkLayerShell.Edge.LEFT) != x:
                GtkLayerShell.set_margin(self, GtkLayerShell.Edge.LEFT, x)
            if GtkLayerShell.get_margin(self, GtkLayerShell.Edge.TOP) != y:
                GtkLayerShell.set_margin(self, GtkLayerShell.Edge.TOP, y)
        elif self.get_position() != (x, y):
            self.move(x, y)

    # hide after revealer animation
    def _on_reveal_finished(self, revealer, _):
        if any(r.get_reveal_child() for r in self.revealers):
            return  # someone still wants to be visible

        if not any(r.get_child_revealed() for r in self.revealers):
            self.set_visible(False)
