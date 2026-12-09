import time
import random
from loguru import logger
from typing import ClassVar
from datetime import datetime
from collections.abc import Callable
from expressive_shapes.shapes.shape_presets import (
    fan,
    gem,
    bun,
    pill,
    star,
    oval,
    arch,
    boom,
    heart,
    arrow,
    sunny,
    flower,
    shield,
    circle,
    square,
    slanted,
    diamond,
    triangle,
    pentagon,
    cookie_4,
    cookie_8,
    clamshell,
    ghost_ish,
    cookie_12,
    very_sunny,
    semicircle,
    pixel_circle,
    organic_blob,
    leaf_clover_4,
    leaf_clover_8,
    puffy_diamond,
    pixel_triangle,
)

from fabric.widgets.box import Box
from fabric.widgets.label import Label
from fabric.widgets.stack import Stack
from fabric.widgets.button import Button
from fabric.widgets.eventbox import EventBox
from fabric.widgets.scrolledwindow import ScrolledWindow
from fabric.utils import invoke_repeater

import icons

from config.config import config
from config.info import IS_WAYLAND

from modules.tile import ToggleTile

from services.animator import Animator
from services.notification_service import Notification, Notifications

from widgets.rounded_image import RoundedImage
from widgets.variable_font_label import VariableIconLabel
from widgets.shapes.expressive.morphing_shapes import ExpressiveShape
from widgets.clipping_box import ClippingBox, OddlySpecificClippingBox

from utils.scale import scaled, scale_css
from utils.helpers import format_accel_to_keybind
from utils.notification_text import get_body_text

from .notification_group import NotificationGroup, resolve_sender_icon
from .common import (
    CollapsingBox,
    build_action_buttons,
    NotificationConfig,
    NotificationNotifier,
    motion_scale,
)

if IS_WAYLAND:
    from widgets.wayland_scrolled_window import AutoSizingScrolledWindow

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GdkPixbuf, Gdk, GLib, Gtk  # type: ignore


class NotificationTile(ToggleTile):
    ICON = icons.material.do_not_disturb_on

    def __init__(self, **kwargs):
        super().__init__("Silent", **kwargs)
        self.set_state(config.SILENT)

    def handle_state_toggle(self, *_):
        # CHANGES CONFIG
        config.SILENT = not config.SILENT
        self.set_state(config.SILENT)


class ActiveNotificationWidget(EventBox):
    _SHAPES: ClassVar = [
        fan,
        gem,
        bun,
        pill,
        star,
        oval,
        arch,
        boom,
        heart,
        arrow,
        sunny,
        flower,
        shield,
        circle,
        square,
        slanted,
        diamond,
        triangle,
        pentagon,
        cookie_4,
        cookie_8,
        clamshell,
        ghost_ish,
        cookie_12,
        very_sunny,
        semicircle,
        pixel_circle,
        organic_blob,
        leaf_clover_4,
        leaf_clover_8,
        puffy_diamond,
        pixel_triangle,
    ]

    def __init__(
        self,
        notification: Notification,
        timeout_callback: callable,
        on_close_callback: callable,
        **kwargs,
    ):
        super().__init__(**kwargs)

        self._notification = notification
        self._notification.shape = getattr(notification, "shape", None)
        self._timeout_callback = timeout_callback
        self._on_close_callback = on_close_callback
        self._on_press_connection = None
        self._closed_connection = None
        self._timeout_repeater_id = None
        self._closing = False  # "closed" received; collapsing before teardown
        self._scaled_pixbuf = None
        self.timestamp = datetime.now()
        self.urgency = notification.urgency

        body_container = CollapsingBox(
            name="notification-box", orientation="v", spacing=scaled(10)
        )
        self._body = body_container
        content_box = Box(spacing=scaled(10))

        try:
            if image_pixbuf := self._notification.image_pixbuf:
                self._scaled_pixbuf = image_pixbuf.scale_simple(
                    NotificationConfig.IMAGE_SIZE,
                    NotificationConfig.IMAGE_SIZE,
                    GdkPixbuf.InterpType.BILINEAR,
                )
                content_box.add(
                    RoundedImage(
                        v_align="start",
                        pixbuf=self._scaled_pixbuf,
                        style=scale_css("border-radius:16px;"),
                    )
                )
            else:
                self._add_image_fallback(content_box)

        except Exception as e:
            logger.error(f"Failed to resolve image_pixbuff: {e}")
            self._add_image_fallback(content_box)

        # TODO: implement real Revealer with animations and Pango pixel length(?)
        self.revealer_btn_label = VariableIconLabel(
            icon_text=icons.material.arrow_forward.symbol(),
            angle=-90,
        )
        self.revealer_btn = Button(
            name="notif-expander-btn",
            child=self.revealer_btn_label,
            on_clicked=self._on_notification_expanded,
        )

        match self.urgency:
            case 0 | 1:
                body_container.add_style_class("normal")
                self.revealer_btn.add_style_class("normal")
            case 2:
                body_container.add_style_class("critical")
                self.revealer_btn.add_style_class("critical")
            case _:
                logger.warning(f"Unknown notification urgency level {self.urgency}")

        self.notif_body_label = Label(
            label=get_body_text(self._notification.body),
            line_wrap="word-char",
            ellipsization="end",
            style_classes="body",
            max_chars_width=NotificationConfig.MAX_CHARS_PER_LINE,
            h_align="start",
        )
        self.notif_body_label.set_lines(NotificationConfig.LINE_LIMIT)

        content_box.add(
            Box(
                spacing=scaled(4),
                orientation="h",
                children=[
                    Box(
                        orientation="v",
                        children=[
                            Box(
                                spacing=scaled(6),
                                h_expand=True,
                                children=[
                                    Label(
                                        label=self._notification.app_name,
                                        h_align="start",
                                        v_expand=True,
                                        style_classes="app-name",
                                        ellipsization="end",
                                        max_chars_width=17,
                                    ),
                                    Box(
                                        style_classes=["notif-dot-separator"],
                                        v_align="center",
                                    ),
                                    Label(
                                        h_expand=True,
                                        label=self.timestamp.strftime("%H:%M"),
                                        h_align="start",
                                        style_classes="timestamp",
                                    ),
                                    self.revealer_btn,
                                ],
                            ),
                            Label(
                                label=self._notification.summary,
                                h_align="start",
                                v_expand=True,
                                style_classes="summary",
                                ellipsization="end",
                                max_chars_width=27,
                            ),
                            self.notif_body_label,
                        ],
                        h_expand=True,
                        v_expand=True,
                    )
                ],
                h_expand=True,
                v_expand=True,
            ).build(
                lambda box, _: box.pack_end(
                    Box(
                        v_expand=True,
                        orientation="v",
                        children=[
                            Button(
                                name="close-button-small",
                                child=VariableIconLabel(
                                    name="close-label-small",
                                    icon_text=icons.material.close.symbol(),
                                ),
                                tooltip_text="Close",
                                style_classes="critical" if self.urgency == 2 else "",
                                on_clicked=lambda *_: self.animate_close(
                                    self._notification.close
                                ),
                            ),
                            Box(),
                        ],
                    ),
                    False,
                    False,
                    0,
                )
            ),
        )
        body_container.add(content_box)

        if actions := self._notification.actions:
            body_container.add(
                Box(
                    spacing=scaled(4),
                    orientation="h",
                    children=build_action_buttons(actions),
                )
            )
        self.add(body_container)

        self._on_press_connection = self.connect(
            "button-press-event", lambda *_: timeout_callback(self)
        )

        self._closed_connection = self._notification.connect(
            "closed", self._on_notification_closed
        )

        timeout = self._get_timeout()
        self._timeout_repeater_id = (
            invoke_repeater(
                timeout,
                lambda: timeout_callback(self),
                initial_call=False,
            )
            if timeout is not None
            else None
        )

    def _get_timeout(self) -> int | None:
        requested = self._notification.timeout
        is_sticky = self.urgency == 2 or requested == 0
        if is_sticky:
            return None
        if requested < 0:
            return config.get("system.NOTIFICATION_SECONDS") * 1000
        return max(requested, NotificationConfig.MIN_TIMEOUT)

    def _add_image_fallback(self, content_box):
        self._notification.shape = self._notification.shape or random.choice(
            self._SHAPES
        )
        if icon := resolve_sender_icon(
            self._notification, NotificationConfig.IMAGE_SIZE
        ):
            content_box.add(icon)
            return
        content_box.add(
            Box(
                name="img-expander",
                style_classes="expand",
                v_align="start",
                children=Box(
                    name="notif-expressive-shape-container",
                    h_expand=True,
                    v_expand=True,
                    children=ExpressiveShape(shape=self._notification.shape),
                ),
            )
        )

    def _on_notification_expanded(self, *_):
        self.revealer_btn_label.set_angle(
            90
            if self.notif_body_label.get_lines() == NotificationConfig.LINE_LIMIT
            else -90
        )
        self.notif_body_label.set_lines(
            NotificationConfig.EXPANDED_LINE_LIMIT
            if self.notif_body_label.get_lines() == NotificationConfig.LINE_LIMIT
            else NotificationConfig.LINE_LIMIT
        )

        if self._timeout_repeater_id is not None:
            GLib.source_remove(self._timeout_repeater_id)
            self._timeout_repeater_id = None

    def animate_close(self, on_done) -> None:
        if self._body.exiting:
            return
        # no timeout / move-to-history while leaving
        if self._timeout_repeater_id is not None:
            GLib.source_remove(self._timeout_repeater_id)
            self._timeout_repeater_id = None

        def _done() -> None:
            if self.get_parent() is not None:
                on_done()

        self._body.animate_exit(_done)

    def _on_notification_closed(self, *_):
        if self._closing:
            return
        self._closing = True
        try:
            self._on_close_callback(self)  # drop from the active list right away
        except Exception as e:
            logger.error(f"Error in on_close_callback: {e}")

        if self._body.exiting or not self.get_mapped() or self.get_parent() is None:
            # already collapsed (X button / clear-all) or not on screen
            self._teardown()
            return
        if self._timeout_repeater_id is not None:
            GLib.source_remove(self._timeout_repeater_id)
            self._timeout_repeater_id = None
        # closed by the app (or from history): leave with the same collapse
        self._body.animate_exit(self._teardown)

    def discard(self) -> None:
        self._closing = True
        self._body._stop()
        self._teardown()

    def _teardown(self) -> None:
        try:
            if parent := self.get_parent():
                parent.remove(self)
            self.destroy()
        except Exception as e:
            logger.error(f"Error in _on_notification_closed: {e}")
        finally:
            self.cleanup()

    def cleanup(self):
        if self._timeout_repeater_id is not None:
            GLib.source_remove(self._timeout_repeater_id)
            self._timeout_repeater_id = None

        if self._on_press_connection:
            self.disconnect(self._on_press_connection)
            self._on_press_connection = None

        if self._closed_connection and self._notification:
            self._notification.disconnect(self._closed_connection)
            self._closed_connection = None

        self._scaled_pixbuf = None

        logger.debug("NotificationWidget cleaned up")


class CarouselIcon(Box):
    def __init__(self, group: NotificationGroup, on_clicked=None, **kwargs):
        super().__init__(name="notif-carousel-icon", **kwargs)
        self.app_name = group.app_name

        self.icon = Box(
            v_align="center",
            style=scale_css("min-width:18px; min-height:18px;"),
            children=group.get_icon(),
        )

        self._btn = Button(
            child=self.icon,
            tooltip_text=group.app_name,
            on_clicked=lambda *_: on_clicked() if on_clicked else None,
        )
        self.children = [self._btn]
        self.show_all()

    def measured_width(self) -> int:
        w = self.get_allocation().width
        return w if w else self.get_preferred_width()[0]


class NotificationGroupCarousal(Box):
    SPACING = scaled(8)

    def __init__(
        self,
        main_scrolled_window: ScrolledWindow,
        main_viewport: Box,
        on_icon_clicked: Callable | None = None,
        **kwargs,
    ):
        super().__init__(
            name="notif-carousal", orientation="h", h_expand=True, **kwargs
        )

        self._main_scrolled = main_scrolled_window
        self._main_viewport = main_viewport
        self._main_vadj = main_scrolled_window.get_vadjustment()
        self._on_icon_clicked = on_icon_clicked

        self._icons: dict[str, CarouselIcon] = {}
        self._animator = Animator(
            bezier_curve=(0.15, 0.88, 0.68, 0.95), duration=0.15, tick_widget=self
        )
        self._animator.connect("notify::value", self.do_update)

        self._last_overflow_order = []
        self._icon_order: list[str] = []  # last order applied to _icon_row
        self._spacer_width = -1
        self._recompute_pending = False
        self._anim_source_id = None

        self._spacer = Box(name="notif-carousal-spacer")
        self.dot_placeholder = Box(style="min-width:1px; min-height:1px;")

        self._icon_row = Box(
            orientation="h",
            h_expand=True,
            spacing=self.SPACING,
        )
        self._icon_row.pack_end(self._spacer, False, False, 0)

        self.scrolled = ScrolledWindow(
            name="notif-carousal-scroller",
            h_scrollbar_policy="external",
            v_scrollbar_policy="external",
            min_content_size=(
                scaled(364),  # (18+SPACING)*x
                scaled(10),
            ),
            max_content_size=(
                scaled(364),
                NotificationConfig.WINDOW_MAX_HEIGHT,
            ),
            child=self._icon_row,
        )
        self._hadj = self.scrolled.get_hadjustment()

        self.scrolled_container_wrapper = Box(
            name="notif-carousal-box", children=self.scrolled
        )

        self.stack = Stack(
            interpolate_size=True,
            transition_duration=250,
            transition_type="crossfade",
            children=[self.dot_placeholder, self.scrolled_container_wrapper],
        )
        self.stack.set_homogeneous(False)

        self.children = [
            Box(
                style=scale_css("min-width: 384px;"),
                h_align="center",
                h_expand=True,
                children=self.stack,
            )
        ]

        self._main_vadj.connect("value-changed", lambda *_: self._queue_recompute())
        self._main_vadj.connect("changed", lambda *_: self._queue_recompute())
        self._main_viewport.connect("size-allocate", lambda *_: self._queue_recompute())
        self.scrolled.connect("size-allocate", self._on_own_size_allocate)

    def _on_own_size_allocate(self, widget, allocation):
        # only on a real width change: this runs on every allocation, and
        # recomputing from here unconditionally kept the layout looping
        if allocation.width == self._spacer_width:
            return
        self._spacer_width = allocation.width
        self._spacer.set_size_request(allocation.width, -1)
        self._queue_recompute()

    def sync(self, groups: list) -> None:
        current = {g.app_name for g in groups}
        changed = False

        # icons left of the view are scrolled past; removing one shifts the row
        # left under a fixed scroll value, so the visible icons would jump and
        # then animate back. Pull the scroll value back by the same amount.
        shift = 0.0
        view_left = self._hadj.get_value()
        for app_name in list(self._icons.keys()):
            if app_name not in current:
                icon = self._icons.pop(app_name)
                alloc = icon.get_allocation()
                if icon.get_mapped() and alloc.x + alloc.width <= view_left + 0.5:
                    shift += alloc.width + self.SPACING
                if icon.get_parent() is self._icon_row:
                    self._icon_row.remove(icon)
                # destroys the app icon as well from NotificationGroup. So you'll have
                # to re-resolve it again (done by NotificationGroup.get_icon()).
                icon.destroy()
                changed = True

        if shift:
            self._animator.stop()
            self._hadj.set_value(max(0.0, view_left - shift))

        for group in groups:
            if group.app_name not in self._icons:
                icon = CarouselIcon(
                    group,
                    on_clicked=lambda g=group: (
                        self._on_icon_clicked and self._on_icon_clicked(g)
                    ),
                )
                self._icons[group.app_name] = icon
                self._icon_row.add(icon)
                icon.show_all()
                changed = True

        if changed:
            self._icon_order = []  # icons added/removed: positions must be re-applied
            self._queue_recompute()

    def _queue_recompute(self):
        if self._recompute_pending:
            return
        self._recompute_pending = True
        GLib.idle_add(self._do_recompute)

    def _do_recompute(self):
        self._recompute_pending = False

        top = self._main_vadj.get_value()
        bottom = top + self._main_vadj.get_page_size()

        overflow_order = []
        for child in self._main_viewport.get_children():
            app_name = getattr(child, "app_name", None)
            if app_name is None or app_name not in self._icons:
                continue
            # a group collapsing away ends up 0px tall right at the bottom edge,
            # which would count as "scrolled out of view" and flash the row in
            if getattr(child, "exiting", False) or child.get_allocated_height() <= 1:
                continue
            if child.get_allocation().y >= bottom:
                overflow_order.append(app_name)

        self._set_has_overflow(bool(overflow_order))

        self._last_overflow_order = overflow_order

        if not overflow_order:
            return False

        rest = [name for name in self._icons if name not in overflow_order]
        order = [*rest, *overflow_order]
        # reorder_child() queues a resize even when nothing moves; that resize
        # re-allocated us -> recompute -> reorder -> ... a relayout every frame
        if order != self._icon_order:
            self._icon_order = order
            for index, app_name in enumerate(order, start=1):
                self._icon_row.reorder_child(self._icons[app_name], index)

        target = sum(self._icons[name].measured_width() + self.SPACING for name in rest)
        self._animate_scroll_to(target)
        return False

    def get_hidden_row_height(self) -> int:
        row = self.scrolled_container_wrapper.get_preferred_height().natural_height
        return max(0, row - self.stack.get_preferred_height().natural_height)

    def _set_has_overflow(self, has_overflow: bool) -> None:
        target_child = (
            self.scrolled_container_wrapper if has_overflow else self.dot_placeholder
        )
        if self.stack.get_visible_child() is target_child:
            return

        self.stack.set_visible_child(target_child)

    def _animate_scroll_to(self, target: float, duration_ms: int = 150):
        hadj = self._hadj
        upper = max(0.0, hadj.get_upper() - hadj.get_page_size())
        target = max(0.0, min(target, upper))
        start = hadj.get_value()

        animator = self._animator

        if animator.playing and abs(animator.max_value - target) < 1.0:
            return

        if abs(target - start) < 1.0:
            animator.stop()
            hadj.set_value(target)
            return

        animator.pause()
        animator.min_value = start
        animator.max_value = target
        animator.value = start

        animator.play()

    def do_update(self, anim, pspec):
        self._hadj.set_value(anim.value)


class NotificationManager:
    def __init__(self, **kwargs):
        super().__init__(
            **kwargs,
        )

        self.last_hover_time = 0
        self._notification_service = None
        self._active_notifications = []
        self._is_open = False  # single source of truth for panel visibility
        self._clearing = False  # clear-all animation running
        self._arrivals: list[float] = []  # recent arrival times, for burst mode

        try:
            self._notification_service = Notifications()
            self._notification_service.connect(
                "notification_added", self._handle_notification_added
            )
            self._notification_service.connect(
                "notification_replaced", self._handle_notification_replaced
            )
        except Exception as e:
            logger.error(f"Failed to setup notification service: {e}")

        self._notification_sig_emittor = NotificationNotifier()

        self.viewport = Box(
            orientation="v",
            size=(NotificationConfig.WINDOW_WIDTH, 2),
            v_align="end",
        )
        self._groups: dict[str, NotificationGroup] = {}  # keyed by app_name

        self.scrolled_window = (
            AutoSizingScrolledWindow(
                name="notification-scrolled-window",
                size=2,
                h_scrollbar_policy="external",
                v_scrollbar_policy="external",
                max_content_size=(
                    NotificationConfig.WINDOW_WIDTH,
                    NotificationConfig.WINDOW_MAX_HEIGHT,
                ),
                child=self.viewport,
            )
            if IS_WAYLAND
            else ScrolledWindow(
                name="notification-scrolled-window",
                size=2,
                h_scrollbar_policy="external",
                v_scrollbar_policy="external",
                max_content_size=(
                    NotificationConfig.WINDOW_WIDTH,
                    NotificationConfig.WINDOW_MAX_HEIGHT,
                ),
                child=self.viewport,
            )
        )

        self.notification_carousal = NotificationGroupCarousal(
            main_scrolled_window=self.scrolled_window,
            main_viewport=self.viewport,
            on_icon_clicked=self._scroll_to_group,
        )

        self.notification_content = ClippingBox(
            name="notification-window-container",
            orientation="v",
            children=[
                OddlySpecificClippingBox(
                    radii=[0, 0, scaled(25), scaled(25)],
                    children=self.scrolled_window,
                ),
                self.notification_carousal,
            ],
        )

        self.active_notifications_box = Box(
            size=2, orientation="v", spacing=NotificationConfig.SPACING
        )

        # TODO
        self.silent_btn = Button(
            # name="notification-reveal-btn",
            child=VariableIconLabel(
                name="notification-reveal-label",
                icon_text=icons.material.notifications.symbol(),
            ),
            tooltip_text="Show/Hide notifications",
            on_clicked=lambda *_: self.handle_silent_state_toggle(),
        )
        self.clear_btn = Button(
            # name="notification-reveal-btn",
            child=VariableIconLabel(
                name="notification-clear-label",
                icon_text=icons.material.trash_material.symbol(),
            ),
            tooltip_text="Clear notifications",
            on_clicked=lambda *_: self.close_all_notifications(),
        )

        self.notification_history = Box(
            orientation="v",
            style=f"min-height:{NotificationConfig.WINDOW_MIN_HEIGHT}px",
            h_expand=True,
            children=[
                Box(
                    spacing=NotificationConfig.SPACING,
                    children=[
                        Box(
                            orientation="v",
                            children=[
                                self.notification_content,
                            ],
                        ),
                    ],
                    v_align="start",
                ),
            ],
        )

        self.notification_history.get_controls = self.get_controls
        self.notification_history.register_keybindings = self.register_keybindings
        self.notification_history.unregister_keybindings = self.unregister_keybindings
        self.active_notifications_box.get_controls = self.get_controls

        self.notification_history.connect("map", self.on_map)
        self.notification_history.connect(
            "unmap", lambda *_: self.unregister_keybindings()
        )

    def on_map(self, widget):
        self.register_keybindings()
        if self._notification_sig_emittor.has_unread:
            self._notification_sig_emittor.has_unread = False
        if self._notification_sig_emittor.has_urgent_unread:
            self._notification_sig_emittor.has_urgent_unread = False

    def _keybindings(self):
        notif_bindings = config.get("bindings.modules.notifications")
        return {
            # "d": self.del_last_notif, # kill last
            format_accel_to_keybind(
                notif_bindings["notifications.clear_all"]
            ): self.close_all_notifications,
        }

    def register_keybindings(self):
        window = self.notification_history.get_toplevel()
        for key, handler in self._keybindings().items():
            window.add_keybinding(key, lambda *_, h=handler: h())

    def unregister_keybindings(self):
        window = self.notification_history.get_toplevel()
        for key in self._keybindings():
            window.remove_keybinding(key)

    # TODO: sync system
    def handle_silent_state_toggle(self, *_):
        return
        # CHANGES CONFIG
        # config.SILENT = not config.SILENT
        # if self.silent_btn is not None:
        #     self.silent_btn.add_style_class("active")

    # burst mode: this many arrivals within the window = a flood. Motion is
    # skipped until it calms down, so animations never pile up.
    BURST_COUNT = 3
    BURST_WINDOW = 0.5  # seconds

    def _note_arrival(self) -> bool:
        now = time.monotonic()
        self._arrivals = [t for t in self._arrivals if now - t < self.BURST_WINDOW]
        self._arrivals.append(now)
        return len(self._arrivals) >= self.BURST_COUNT

    def _handle_notification_added(self, source, notification_id: int):
        if not self._notification_service:
            return

        try:
            notification = self._notification_service.get_notification_from_id(
                notification_id
            )
            if not notification:
                logger.warning(f"Failed to get notification with ID: {notification_id}")
                return

            burst = self._note_arrival()
            notification_widget = ActiveNotificationWidget(
                notification=notification,
                timeout_callback=self._retire_popup,
                on_close_callback=self.close_active_notification,
            )

            if config.SILENT or self._is_open:
                # arriving while the panel is open: grow into it
                self._move_to_revealer(
                    notification_widget=notification_widget,
                    animate=self._is_open
                    and not burst
                    and self.notification_history.get_mapped(),
                )
            else:
                if (
                    len(self._active_notifications)
                    >= NotificationConfig.MAX_ACTIVE_NOTIFS
                ):
                    # popups already leaving don't count
                    active_children = [
                        c
                        for c in self.active_notifications_box.get_children()
                        if c in self._active_notifications
                    ]
                    if burst:
                        # flood: straight to history, no exit animation
                        self._move_to_revealer(active_children[-1])
                    else:
                        self._retire_popup(active_children[-1])
                self._active_notifications.append(notification_widget)
                self.active_notifications_box.pack_end(
                    notification_widget, True, None, 0
                )
                if not burst:
                    notification_widget._body.animate_enter()

            self._update_ui_state()

        except Exception as e:
            logger.error(f"Failed to handle notification: {e}")

    def _handle_notification_replaced(
        self, source, notification_id: int, old: Notification
    ):
        try:
            notification = source.get_notification_from_id(notification_id)
            notification.shape = getattr(old, "shape", None)
            popup = next(
                (
                    child
                    for child in self.active_notifications_box.get_children()
                    if child._notification is old
                ),
                None,
            )

            if popup in self._active_notifications and not config.SILENT:
                new = ActiveNotificationWidget(
                    notification=notification,
                    timeout_callback=self._retire_popup,
                    on_close_callback=self.close_active_notification,
                )
                box = self.active_notifications_box
                position = box.child_get_property(popup, "position")
                self._active_notifications[self._active_notifications.index(popup)] = (
                    new
                )
                popup.discard()
                box.pack_end(new, True, None, 0)
                box.reorder_child(new, position)
                new.show_all()
                self._update_ui_state()
                return

            if popup is not None:
                popup.discard()

            is_for_history = config.SILENT or self._is_open
            for group in list(self._groups.values()):
                # add_widget swaps the row in this one
                if not (is_for_history and group.app_name == notification.app_name):
                    group.discard(old)

            self._handle_notification_added(source, notification_id)
        except Exception:
            logger.exception("Failed to replace notification")

    def close_active_notification(self, notification_widget: ActiveNotificationWidget):
        # the widget removes itself from the box once its exit animation is done
        if notification_widget in self._active_notifications:
            self._active_notifications.remove(notification_widget)

        self._update_ui_state()

    def _retire_popup(self, notification_widget: ActiveNotificationWidget) -> None:
        if notification_widget not in self._active_notifications:
            return  # already leaving
        if self._is_open or not notification_widget.get_mapped():
            self._move_to_revealer(notification_widget)
            return
        self._active_notifications.remove(notification_widget)
        notification_widget.animate_close(
            lambda: self._move_to_revealer(notification_widget)
        )

    def _move_to_revealer(
        self, notification_widget: ActiveNotificationWidget, animate: bool = False
    ) -> None:
        try:
            if notification_widget._on_press_connection:
                notification_widget.disconnect(notification_widget._on_press_connection)
                notification_widget._on_press_connection = None

            if notification_widget in self._active_notifications:
                self._active_notifications.remove(notification_widget)
            if notification_widget.get_parent() is self.active_notifications_box:
                self.active_notifications_box.remove(notification_widget)

            app_name = notification_widget._notification.app_name
            if app_name not in self._groups:
                group = NotificationGroup(
                    app_name=app_name, on_empty=self._remove_group
                )
                group.connect("timestamp-change", lambda *_: self._resort_viewport())
                self._groups[app_name] = group
                self.viewport.add(group)
                if animate:
                    group.animate_in()
                    animate = False  # the group's own entry covers its first row

            self._groups[app_name].add_widget(notification_widget, animate=animate)

            # mark read
            if (
                not self.notification_history.get_mapped()
                and notification_widget.urgency in (1, 2)
            ):
                emitter = self._notification_sig_emittor
                emitter.has_unread = True
                if notification_widget.urgency == 2:
                    emitter.has_urgent_unread = True

            self._update_ui_state()
        except Exception:
            logger.exception(
                "Failed to move notification %r to revealer", notification_widget
            )

    def _remove_group(self, group: NotificationGroup) -> None:
        app_name = group.app_name
        if app_name in self._groups:
            del self._groups[app_name]
        if group.get_parent() is self.viewport:
            self.viewport.remove(group)
        self.notification_carousal.sync(list(self._groups.values()))
        self._update_ui_state()

    def _scroll_to_group(self, group) -> None:
        children = self.viewport.get_children()
        if group not in children:
            return
        first_y = children[0].get_allocation().y
        self._main_scrolled_window_adjust(group.get_allocation().y - first_y)

    def _main_scrolled_window_adjust(self, y: int) -> None:
        vadj = self.scrolled_window.get_vadjustment()
        vadj.set_value(min(y, vadj.get_upper() - vadj.get_page_size()))

    def _group_sort_key(self, group: NotificationGroup):
        # urgency DESC, latest timestamp DESC
        return (-group.max_urgency, -group.latest_timestamp)

    def _resort_viewport(self) -> None:
        groups = sorted(self._groups.values(), key=self._group_sort_key)

        # reorder_child() queues a resize even when nothing moves; only touch
        # the viewport when the order actually changed
        current = [c for c in self.viewport.get_children() if c in groups]
        if current != groups:
            for index, group in enumerate(groups):
                self.viewport.reorder_child(group, index)

        self.notification_carousal.sync(groups)

    def _update_ui_state(self):
        widget = self.clear_btn.get_children()[0]
        icon = (
            icons.material.trash_material.symbol()
            if self._is_open
            else icons.nerd.trash_up.symbol()
        )
        widget.set_icon(icon)

    def _handle_hover_reveal(self, source, event):
        if (
            event.detail == Gdk.NotifyType.INFERIOR
        ):  # hovering to a child widget, don't toggle
            return

        now = time.time()
        if now - self.last_hover_time < 0.3:
            return  # ignore rapid flickers
        self.last_hover_time = now

        self.toggle_notification_stack_reveal()

    def _drain_active_into_groups(self) -> None:
        for notification_widget in self._active_notifications[:]:
            self._move_to_revealer(notification_widget)

    def open_notification_stack(self):
        self._is_open = True
        self._fit_to_monitor()
        GLib.idle_add(self._drain_active_into_groups)
        self._update_ui_state()

    def _fit_to_monitor(self):
        # the list has no window until first shown
        window = self.scrolled_window.get_toplevel().get_window()
        if window is None:
            return
        monitor = Gdk.Display.get_default().get_monitor_at_window(window)
        # the app row only shows once the cap makes the list overflow
        around = (
            get_height_around(self.scrolled_window)
            + self.notification_carousal.get_hidden_row_height()
        )
        room = monitor.get_workarea().height - around - NotificationConfig.SCREEN_MARGIN
        height = max(
            NotificationConfig.WINDOW_MIN_HEIGHT,
            min(NotificationConfig.WINDOW_MAX_HEIGHT, room),
        )
        # gtk refuses a max under the min
        self.scrolled_window.set_min_content_height(-1)
        self.scrolled_window.set_max_content_height(height)

    def close_notification_stack(self):
        self._is_open = False
        self._update_ui_state()

    def toggle_notification_stack_reveal(self):
        try:
            if not self._is_open:
                self.open_notification_stack()
            else:
                self.close_notification_stack()
        except Exception as e:
            logger.error(f"Failed to toggle notification stack: {e}")

    def close_all_notifications(self, *_) -> None:
        if self._clearing:
            return
        if self._is_open:
            leaving = self._take_visible_groups()
            # stagger bottom-up: the lowest group leaves first (siblings share a
            # parent, so allocation y is their on-screen order)
            leaving.sort(key=lambda g: g.get_allocation().y, reverse=True)
        else:
            leaving = [w for w in self._active_notifications if w.get_mapped()]
            leaving.sort(key=lambda w: w.get_allocation().y)
        if not leaving:
            self._close_all_now()
            return

        # items leave one after another (staggered), the real teardown runs
        # once the last one is gone
        self._clearing = True
        remaining = [len(leaving)]

        def _finish() -> bool:
            if self._clearing:
                self._clearing = False
                self._close_all_now()
            return GLib.SOURCE_REMOVE

        def _item_done(dismiss) -> None:
            # dismiss each item as soon as its own animation ends; waiting for
            # the last one would let finished items pop back in meanwhile
            try:
                dismiss()
            except Exception as e:
                logger.error(f"Failed to dismiss notification(s): {e}")
            remaining[0] -= 1
            if remaining[0] == 0:
                _finish()

        # the whole stagger fits in a fixed budget, so many groups don't drag on
        step = int(min(45, 240 // max(len(leaving) - 1, 1)) * motion_scale())
        for index, item in enumerate(leaving):
            delay = index * step
            if self._is_open:
                item.animate_out(delay, lambda g=item: _item_done(g._dismiss_all))
            else:
                GLib.timeout_add(
                    max(delay, 1),
                    lambda w=item: (
                        w.animate_close(lambda: _item_done(w._notification.close))
                        or GLib.SOURCE_REMOVE
                    ),
                )

        # safety net: an interrupted animation must never leave clear-all stuck
        GLib.timeout_add(step * len(leaving) + 1000, _finish)

    def _take_visible_groups(self) -> list[NotificationGroup]:
        vadj = self.scrolled_window.get_vadjustment()
        top = vadj.get_value()
        bottom = top + vadj.get_page_size()

        visible, hidden, removed_above = [], [], 0
        for group in self._groups.values():
            if not group.get_mapped():
                hidden.append(group)
                continue
            alloc = group.get_allocation()
            if alloc.y + alloc.height <= top:
                hidden.append(group)
                removed_above += alloc.height + NotificationConfig.SPACING
            elif alloc.y >= bottom:
                hidden.append(group)
            else:
                visible.append(group)

        for group in hidden:
            try:
                group._dismiss_all()
            except Exception as e:
                logger.error(f"Failed to dismiss group {group.app_name}: {e}")

        if removed_above:
            # content above the view is gone: scroll up by the same amount so
            # the visible groups stay where they are
            vadj.set_value(max(0.0, top - removed_above))

        return [g for g in visible if g.get_parent() is not None]

    def _close_all_now(self) -> None:
        # iterate over a COPY!!! popups mid-exit are only in the box, not the list
        popups = self._active_notifications[:]
        popups += [
            c for c in self.active_notifications_box.get_children() if c not in popups
        ]
        for widget in popups:
            try:
                widget._notification.close()
            except Exception:
                try:
                    if widget in self._active_notifications:
                        self._active_notifications.remove(widget)
                    if widget.get_parent():
                        widget.get_parent().remove(widget)
                    widget.cleanup()
                    widget.destroy()
                except Exception as e:
                    logger.error(f"Failed to cleanup active notification: {e}")

        for group in list(self._groups.values()):
            group._dismiss_all()

        self._groups.clear()
        self._active_notifications.clear()
        self.notification_carousal.sync([])
        self._update_ui_state()

    def get_notifications_box(self):
        return self.notification_history

    def get_active_notifications_box(self):
        return self.active_notifications_box

    def get_controls(self):
        return [self.clear_btn]

    def destroy(self):
        if self._notification_service:
            try:
                self._notification_service.disconnect_by_func(
                    self._handle_notification_added
                )
                self._notification_service.disconnect_by_func(
                    self._handle_notification_replaced
                )
            except Exception:
                logger.error("Failed to disconnect notification added handler")
            self._notification_service = None

        self._close_all_now()
        super().destroy()


def get_height_around(widget: Gtk.Widget) -> int:
    height = 0
    while (parent := widget.get_parent()) is not None:
        # mid-transition stacks report the old page
        if not isinstance(parent, Gtk.Stack):
            height += (
                parent.get_preferred_height().natural_height
                - widget.get_preferred_height().natural_height
            )
        widget = parent
    return height
