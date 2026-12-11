from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .notification import ActiveNotificationWidget

import os
import bisect
import tempfile
from loguru import logger
from datetime import datetime
from functools import lru_cache

from fabric.widgets.box import Box
from fabric.widgets.label import Label
from fabric.widgets.stack import Stack
from fabric.widgets.button import Button
from fabric.widgets.revealer import Revealer

import icons

from config.info import TEMP_DIR

from services.animator import CubicBezierCurves
from services.notification_service import Notification

from utils.helpers import toggle_class
from utils.ui_scale import FONT_SCALE, scaled, fit_chars, scale_css
from utils.icon_resolver import IconResolver
from utils.notification_text import get_body_text

from widgets.rounded_image import RoundedImage
from widgets.variable_font_label import VariableIconLabel
from widgets.clipping_box import AnimatedClippingBox
from widgets.shapes.expressive.morphing_shapes import ExpressiveShape

from .common import (
    CollapsingBox,
    NotificationConfig,
    motion_scale,
    build_action_buttons,
)

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GdkPixbuf, Gtk, GLib, GObject  # type: ignore


_icon_resolver: IconResolver | None = None


def _get_icon_resolver() -> IconResolver:
    global _icon_resolver
    if _icon_resolver is None:
        _icon_resolver = IconResolver()
        # resolved assets go stale when apps are (un)installed or the theme changes
        _icon_resolver.add_change_callback(_resolve_icon_asset.cache_clear)
        Gtk.IconTheme.get_default().connect(
            "changed", lambda *_: _resolve_icon_asset.cache_clear()
        )
    return _icon_resolver


@lru_cache(maxsize=128)
def _resolve_icon_asset(app_name: str, app_icon: str, has_pixbuf: bool, size: int):
    resolver = _get_icon_resolver()
    theme = Gtk.IconTheme.get_default()

    candidates = filter(None, [app_icon, resolver.get_icon(app_name)])

    for candidate in candidates:
        if candidate.startswith("file://"):
            candidate = GLib.filename_from_uri(candidate)[0]

        if os.path.isabs(candidate) and os.path.exists(candidate):
            return ("file_path", candidate)

        # exists in GTK theme?
        if theme.has_icon(candidate):
            return ("icon_name", candidate)

    if has_pixbuf:
        # only returning a token showing we should use the pixbuf
        return ("pixbuf", None)

    return ("fallback", None)


def resolve_sender_icon(notification: Notification, size: int) -> Gtk.Widget | None:
    icon = notification.app_icon
    if not icon:
        return None
    if icon.startswith("file://"):
        try:
            icon = GLib.filename_from_uri(icon)[0]
        except GLib.Error:
            return None
    if os.path.isabs(icon):
        try:
            pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(icon, size, size, True)
        except GLib.Error:
            return None
        return RoundedImage(
            pixbuf=pixbuf, style=scale_css("border-radius:16px;"), v_align="start"
        )
    if not Gtk.IconTheme.get_default().has_icon(icon):
        return None
    img = Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.INVALID)
    img.set_pixel_size(size)
    img.set_valign(Gtk.Align.START)
    img.show()
    return img


def _resolve_app_icon(notification: Notification, size: int) -> Gtk.Widget:
    has_pixbuf = False
    try:
        pixbuf = notification.image_pixbuf
        has_pixbuf = pixbuf is not None
    except Exception:
        pixbuf = None

    asset_type, asset_value = _resolve_icon_asset(
        notification.app_name, notification.app_icon, has_pixbuf, size
    )

    if asset_type == "icon_name":
        img = Gtk.Image.new_from_icon_name(asset_value, Gtk.IconSize.INVALID)
        img.set_pixel_size(size)
        img.set_valign(Gtk.Align.CENTER)
        img.show()
        return img

    if asset_type == "file_path":
        try:
            file_pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                asset_value, size, size, True
            )
            img = RoundedImage(
                pixbuf=file_pixbuf,
                style=f"border-radius:{size // 4}px;",
                v_align="center",
            )
            img.show()
            return img
        except Exception as e:
            logger.error(f"Failed to resolve file_path app icon: {e}")

    if asset_type == "pixbuf" and pixbuf:
        try:
            resized = pixbuf.scale_simple(size, size, GdkPixbuf.InterpType.BILINEAR)
            img = RoundedImage(
                pixbuf=resized,
                style=f"border-radius:{size // 4}px;",
                v_align="center",
            )
            img.show()
            return img
        except Exception:
            logger.error("Failed to resolve pixbuf app icon")

    # fallback
    fallback = VariableIconLabel(
        name="notification-icon",
        icon_text=icons.material.blur.symbol(),
        style=f"margin: 0px; font-size: {int(size * 0.8 * FONT_SCALE)}px",
        v_align="center",
    )
    fallback.show()
    return fallback


class NotificationWidget(CollapsingBox):
    PAGE_COLLAPSED = "collapsed"
    PAGE_EXPANDED = "expanded"

    @property
    def collapsed_height(self) -> int:
        image_height, padding = scaled(24), 2 * scaled(5)
        _, text_height = self.collapsed_page.get_preferred_height()
        return max(image_height, text_height) + padding

    def __init__(self, notification: Notification, **kwargs):
        super().__init__(name="notification-widget", **kwargs)

        self._notification = notification
        self.on_close_request = None
        self._closed_connection = None
        self._scaled_pixbuf = None
        self.timestamp = notification.time
        self.urgency = notification.urgency
        self._expanded_page_toggle_state = False
        self._timestamp_margin: int | None = None

        self._image_path = self._resolve_image_path(notification)

        self.image_box = self._build_image_box()
        self.collapsed_page = self._build_collapsed_page(notification)
        self.expanded_page = self._build_expanded_page(notification)
        self._actions = Box(
            spacing=scaled(4),
            orientation="h",
            style=scale_css("margin-top: 10px;"),
            children=build_action_buttons(self._notification.actions),
        )
        self._actions_revealer = Revealer(
            transition_duration=250,
            transition_type="slide-up",
            child=self._actions,
            child_revealed=False,
        )

        match self.urgency:
            case 0 | 1:
                self.add_style_class("normal")
                self.image_box.add_style_class("normal")
                self.revealer_btn.add_style_class("normal")
            case 2:
                self.add_style_class("critical")
                self.image_box.add_style_class("critical")
                self.revealer_btn.add_style_class("critical")
            case _:
                logger.warning(f"Unknown notification urgency level {self.urgency}")

        # main stack
        # no interpolate_size: inside a NotificationGroup the group's clip animates
        # the height; the page must reach its final size at once so the group can
        # measure its real target height
        self._stack = Stack(
            transition_duration=150,
            transition_type="crossfade",
            interpolate_size=False,
            h_expand=True,
        )
        self._stack.set_vhomogeneous(False)
        self._stack.set_hhomogeneous(True)
        self._stack.add_named(self.collapsed_page, self.PAGE_COLLAPSED)
        self._stack.add_named(self.expanded_page, self.PAGE_EXPANDED)
        self._stack.set_visible_child_name(self.PAGE_COLLAPSED)

        self.collapsed_page.show_all()
        self.expanded_page.show_all()

        self._closed_connection = notification.connect(
            "closed", self._on_notification_closed
        )

        self.add(
            Box(
                orientation="v",
                h_expand=True,
                children=[
                    Box(
                        h_expand=True,
                        spacing=scaled(10),
                        children=[self.image_box, self._stack],
                    ),
                    self._actions_revealer,
                ],
            )
        )

        self._on_toggle_expanded_page(self.revealer_btn, state=False)

    def set_expanded(self, expanded: bool) -> None:
        self._stack.set_visible_child_name(
            self.PAGE_EXPANDED if expanded else self.PAGE_COLLAPSED
        )

        if self._expanded_page_toggle_state and not expanded:
            # not preserving state cuz it introduces unnecessary
            # complexity to expanded height measurement
            self._on_toggle_expanded_page(self.revealer_btn, state=False)

    def _build_image_box(self) -> Box:
        box = Box(name="img-expander", v_align="start", style_classes="contract")
        if self._image_path is None:
            if hasattr(self._notification, "shape"):
                # wrapping in `Box` because adding padding to
                # img-expander messes up height measurement
                box.add(
                    Box(
                        name="notif-expressive-shape-container",
                        h_expand=True,
                        v_expand=True,
                        children=ExpressiveShape(shape=self._notification.shape),
                    )
                )
        else:
            box.set_style(f'background-image: url("{self._image_path}")')
        return box

    def _build_collapsed_page(self, notification: Notification) -> Box:
        summary = notification.summary or ""
        body = notification.body or ""
        max_c = NotificationConfig.MAX_CHARS_PER_COLLAPSED_LINE
        long_summary = len(summary) > max_c

        self._collapsed_summary = Label(
            h_align="start",
            ellipsization="end",
            max_chars_width=max_c,
            style_classes=["notif-summary"],
            label=summary,
        )
        self._collapsed_body = Label(
            h_align="start",
            h_expand=True,
            ellipsization="end",
            line_wrap="word-char",
            max_chars_width=max_c if long_summary else (max_c - len(summary)),
            style_classes=["notif-body"],
            label=get_body_text(body, single_line=True),
        )

        return Box(
            name="notif-collapsed-page",
            orientation="v" if long_summary else "h",
            v_align="center",
            spacing=0 if long_summary else scaled(4),
            children=[self._collapsed_summary, self._collapsed_body],
        )

    def _build_expanded_page(self, notification: Notification) -> Box:
        summary = notification.summary or ""
        body = notification.body or ""
        time_text = datetime.fromtimestamp(self.timestamp).strftime("%H:%M")
        max_c = NotificationConfig.MAX_CHARS_PER_LINE

        # expander button
        self.revealer_btn_label = VariableIconLabel(
            icon_text=icons.material.arrow_forward.symbol(), angle=-90
        )
        self.revealer_btn = Button(
            name="notif-expander-btn",
            v_align="start",
            child=self.revealer_btn_label,
            on_clicked=self._on_toggle_expanded_page,
        )

        # dot separator
        self.separator = Revealer(
            child=Box(style_classes=["notif-dot-separator"], v_align="center"),
            child_revealed=True,
            transition_duration=150,
            transition_type="crossfade",
        )

        # expanded
        summary_short = Label(
            h_align="start",
            ellipsization="end",
            max_chars_width=max_c - 11,
            style_classes=["notif-summary"],
            label=summary,
        )
        # first measured before the window font applies
        summary_short.connect("size-allocate", self._on_summary_short_allocated)
        self._expanded_summary_short = Box(
            spacing=scaled(6),
            children=[summary_short, self.separator],
        )
        expanded_body_short = Label(
            h_align="start",
            ellipsization="end",
            max_chars_width=max_c,
            line_wrap="word-char",
            style_classes=["notif-body"],
            label=get_body_text(body),
        )
        expanded_body_short.set_lines(NotificationConfig.LINE_LIMIT)

        expanded_summary_long = Label(
            h_align="start",
            ellipsization="end",
            max_chars_width=max_c,
            style_classes=["notif-summary"],
            label=summary,
        )
        expanded_body_long = Label(
            h_align="start",
            max_chars_width=max_c,
            line_wrap="word-char",
            style_classes=["notif-body"],
            label=get_body_text(body),
        )

        self._expanded_short = Box(
            orientation="v",
            children=[self._expanded_summary_short, expanded_body_short],
        )
        self._expanded_long = Box(
            orientation="v",
            children=[expanded_summary_long, expanded_body_long],
        )

        self._expanded_stack = Stack(
            transition_duration=150,
            transition_type="crossfade",
            interpolate_size=True,
            children=[self._expanded_short, self._expanded_long],
        )
        self._expanded_stack.set_homogeneous(False)

        close_btn = Button(
            name="close-button-small",
            v_align="start",
            child=VariableIconLabel(
                name="close-label-small",
                icon_text=icons.material.close.symbol(),
            ),
            tooltip_text="Close",
            style_classes="critical" if self.urgency == 2 else "",
            on_clicked=lambda *_: self._request_close(),
        )

        self._timestamp_label = Label(
            label=time_text,
            h_align="start",
            h_expand=True,
            style_classes=["notif-timestamp"],
        )
        self.top_row = Box(h_expand=True, children=[self._timestamp_label])

        return Box(
            name="notif-expanded-page",
            orientation="h",
            h_expand=True,
            spacing=scaled(10),
            children=[
                Box(
                    orientation="v",
                    spacing=scaled(2),
                    h_expand=True,
                    v_align="center",
                    children=[self.top_row, self._expanded_stack],
                ),
                Box(
                    style=scale_css("margin-left: -38px;"),
                    spacing=scaled(6),
                    children=[self.revealer_btn, close_btn],
                ),
            ],
        )

    def _on_toggle_expanded_page(self, btn, state: bool | None = None):
        expanded = not self._expanded_page_toggle_state if state is None else state
        self._expanded_page_toggle_state = expanded

        self.revealer_btn_label.set_angle(90 if expanded else -90)

        if expanded:
            self.separator.unreveal()
            self._actions_revealer.reveal()
            self._expanded_stack.set_visible_child(self._expanded_long)
            self._timestamp_margin = None
            self.top_row.set_style(
                scale_css("transition: all 0.15s linear; margin: 2px;")
            )
        else:
            self.separator.reveal()
            self._actions_revealer.unreveal()
            self._place_timestamp_inline()
            self._expanded_stack.set_visible_child(self._expanded_short)

    def _on_summary_short_allocated(self, *_):
        if not self._expanded_page_toggle_state:
            self._place_timestamp_inline()

    def _place_timestamp_inline(self):
        _, summary_width = self._expanded_summary_short.get_preferred_width()
        margin = summary_width + scaled(8)
        # restyling reallocates the summary
        if margin == self._timestamp_margin:
            return
        self._timestamp_margin = margin
        self.top_row.set_style(
            f"transition: all 0.15s linear;margin: {scaled(2)}px {scaled(2)}px"
            f" {scaled(-23)}px {margin}px;"
        )

    def _resolve_image_path(self, notification) -> str | None:
        try:
            if pixbuf := self._notification.image_pixbuf:
                resized = pixbuf.scale_simple(
                    NotificationConfig.IMAGE_SIZE,
                    NotificationConfig.IMAGE_SIZE,
                    GdkPixbuf.InterpType.BILINEAR,
                )
                pixbuf = resized or pixbuf
                tmp_dir = os.path.join(TEMP_DIR, "notif-imgs")
                os.makedirs(tmp_dir, exist_ok=True)
                with tempfile.NamedTemporaryFile(
                    suffix=".png",
                    delete=False,
                    dir=tmp_dir,
                    prefix=f"notif-{notification.id}-",
                ) as tmp:
                    tmp_name = tmp.name
                pixbuf.savev(tmp_name, "png", [], [])
                return tmp_name
        except Exception:
            logger.error("Couldn't resolve image path")

        return None

    def _close_notification(self) -> None:
        if hasattr(self._notification, "close"):
            self._notification.close()

    def _request_close(self) -> None:
        if self.on_close_request is not None:
            self.on_close_request(self)
        else:
            self.animate_exit(self._close_notification)

    def _on_notification_closed(self, *_):
        self.discard()

    def discard(self) -> None:
        try:
            self.destroy()
        except Exception as e:
            logger.error(f"NotificationWidget destroy failed: {e}")
        finally:
            self.cleanup()

    def cleanup(self):
        if self._closed_connection is not None and self._notification is not None:
            try:
                self._notification.disconnect(self._closed_connection)
            except Exception as e:
                logger.error(f"Failed to disconnect close connection handler: {e}")
            self._closed_connection = None

        self._scaled_pixbuf = None

        if self._image_path is not None:
            try:
                os.remove(self._image_path)
            except FileNotFoundError:
                pass
            except OSError as e:
                logger.warning(f"Could not remove notification image: {e}")
            self._image_path = None

        logger.debug("NotificationWidget cleaned up")


class NotificationGroup(AnimatedClippingBox):
    # dont look at me funny now. I was tired trying to figure out what went wrong with @Signal
    __gsignals__ = {  # noqa: RUF012
        "timestamp-change": (GObject.SignalFlags.RUN_LAST, None, (int,)),
    }

    @property
    def count(self) -> int:
        return len(self._widgets)

    @property
    def max_urgency(self) -> int:
        return self._max_urgency

    @property
    def latest_timestamp(self) -> float:
        return self._latest_timestamp

    @property
    def exiting(self) -> bool:
        return self._exiting

    @staticmethod
    def _set_widget_expand_style(widget: NotificationWidget, expanded: bool) -> None:
        add_class, remove_class = (
            ("expand", "contract") if expanded else ("contract", "expand")
        )
        toggle_class(widget.image_box, remove_class, add_class)
        toggle_class(widget, remove_class, add_class)

    def __init__(
        self, app_name: str, on_empty: callable[[NotificationGroup], None], **kwargs
    ):
        super().__init__(
            name="notif-group-container",
            orientation="v",
            max_height=AnimatedClippingBox._COLLAPSED_HEIGHT_DEFAULT,
            duration=0.25,
            contracting_bezier_curve=CubicBezierCurves.EXPRESSIVE,
            expanding_bezier_curve=CubicBezierCurves.EMPHASIS,
            max_overshoot_value=scaled(30),
            fixed_height_animation=True,
            **kwargs,
        )
        self.app_name = app_name
        self._on_empty = on_empty
        # own gap, so it shrinks with us on removal
        self.set_margin_top(NotificationConfig.SPACING)
        self._widgets: list[NotificationWidget] = []
        self._max_urgency = 0
        self._latest_timestamp = 0.0
        self._expanded = False  # start collapsed
        self._toggle_generation = 0
        self._batch_removing = False
        self._exiting = False  # animate_out running
        self._entering = False  # animate_in running
        self._cancel_enter: Callable[[], None] | None = None
        self._exit_callbacks: list[Callable[[], None]] = []
        self._current_icon_source: str | None = None

        self._icon_slot = Box(
            v_align="center", style=scale_css("min-width:28px; min-height:28px;")
        )

        self._count_label = Label(
            style_classes=["notif-group-count"],
            label="",
            visible=False,
        )
        self._count_label.set_no_show_all(True)

        self._toggle_icon = VariableIconLabel(
            style_classes="notif-toggle-arrow",
            icon_text=icons.material.arrow_forward.symbol(),
            angle=-90,  # pointing down = collapsed
        )
        self._toggle_btn = Button(
            name="notif-group-toggle-btn",
            v_align="start",
            child=Box(children=[self._count_label, self._toggle_icon]),
            on_clicked=self._toggle_expand,
        )
        self._dismiss_btn = Button(
            name="notif-group-clear-btn",
            child=Box(
                spacing=scaled(4),
                children=[
                    Label(label="Clear", style="color: var(--foreground)"),
                    VariableIconLabel(
                        icon_text=icons.material.mop.symbol(),
                        style="color: var(--foreground)",
                    ),
                ],
            ),
            tooltip_text="Dismiss all",
            on_clicked=lambda *_: self.animate_out(1, self._dismiss_all),
        )

        self.timestamp_label = Label(
            h_expand=True,
            label="",
            h_align="start",
            style_classes=["timestamp"],
        )
        self.time_revealer = Revealer(
            transition_duration=NotificationConfig.TRANSITION_DURATION,
            transition_type="crossfade",
            child=Box(
                spacing=scaled(6),
                children=[
                    Box(
                        style_classes=["notif-dot-separator"],
                        v_align="center",
                    ),
                    self.timestamp_label,
                ],
            ),
            child_revealed=True,
        )

        self._top_row = Box(
            spacing=scaled(6),
            children=[
                self._icon_slot,
                Box(
                    spacing=scaled(6),
                    h_expand=True,
                    children=[
                        Label(
                            label=app_name,
                            style_classes=["notif-group-app-name"],
                            h_align="start",
                            ellipsization="end",
                            max_chars_width=fit_chars(20),
                        ),
                        self.time_revealer,
                    ],
                ),
                self._toggle_btn,
                self._dismiss_btn,
            ],
        )

        self._header = Box(
            name="notif-group-header",
            orientation="v",
            spacing=scaled(4),
            children=[self._top_row],
        )

        self._children_box = Box(
            name="notif-group-children-box",
            orientation="v",
        )

        self._collapsed_height = AnimatedClippingBox._COLLAPSED_HEIGHT_DEFAULT

        self.add(self._header)
        self.add(self._children_box)

        self._header.connect("size-allocate", self._on_header_allocated)

        # init collapsed state
        GLib.idle_add(lambda: self._toggle_expand(self._toggle_btn, self._expanded))

    def add_widget(
        self, widget: ActiveNotificationWidget, animate: bool = False
    ) -> None:
        notif = widget._notification
        replaced = next(
            (w for w in self._widgets if w._notification.id == notif.id), None
        )
        if replaced is not None and replaced._notification is notif:
            return

        new_widget = NotificationWidget(notification=notif)

        if self._expanded:
            new_widget.set_expanded(True)
            self._set_widget_expand_style(new_widget, True)
        else:
            new_widget.add_style_class("contract")

        new_widget.on_close_request = self._close_widget_animated
        new_widget.connect("destroy", self._on_widget_destroyed)

        insert_key = self._sort_key(new_widget)
        keys = [self._sort_key(w) for w in self._widgets]
        idx = bisect.bisect_left(keys, insert_key)

        timestamp_changed = new_widget.timestamp > self._latest_timestamp
        self._latest_timestamp = max(self._latest_timestamp, new_widget.timestamp)
        self._max_urgency = max(self._max_urgency, new_widget.urgency)

        self._widgets.insert(idx, new_widget)
        self._children_box.pack_end(new_widget, True, None, 0)

        gtk_position = len(self._widgets) - 1 - idx
        self._children_box.reorder_child(new_widget, gtk_position)

        if animate and self.get_mapped() and not self._entering:
            # the row grows in; the group's height follows it
            new_widget.animate_enter()

        if replaced is not None:
            # after the insert, or a group of one empties and goes away
            replaced.discard()
            self._current_icon_source = None

        self._sync_header()
        self._refresh_height()

        if timestamp_changed:
            self.emit("timestamp-change", new_widget.timestamp)

    def discard(self, notification: Notification) -> None:
        for widget in self._widgets[:]:
            if widget._notification is notification:
                widget.discard()

    def remove_widget(self, widget: NotificationWidget) -> None:
        if widget in self._widgets:
            self._widgets.remove(widget)

        if widget.get_parent() is self._children_box:
            self._children_box.remove(widget)

        if not self._widgets:
            self._max_urgency = 0
            self._latest_timestamp = 0.0
        else:
            if widget.urgency >= self._max_urgency:
                self._max_urgency = max(w.urgency for w in self._widgets)
            if widget.timestamp >= self._latest_timestamp:
                self._latest_timestamp = max(w.timestamp for w in self._widgets)

        if not self._batch_removing:
            self._sync_header()
            self._refresh_height()
        if not self._widgets:
            self._on_empty(self)

    def _resort(self) -> None:
        self._widgets.sort(key=self._sort_key, reverse=True)

    def _sort_key(self, w: NotificationWidget):
        return (-w.urgency, -w.timestamp)

    def _rebuild_children_box(self) -> None:
        for child in self._children_box.get_children():
            self._children_box.remove(child)
        for widget in self._widgets:
            self._children_box.pack_end(widget, True, None, 0)

    def _sync_header(self) -> None:
        n = self.count

        self._count_label.set_label(str(n) if n > 1 else "")
        self._count_label.set_visible(n > 1)

        if self.max_urgency == 2:
            self._toggle_btn.add_style_class("critical")
        else:
            self._toggle_btn.remove_style_class("critical")

        top = self._top_widget()
        self.timestamp_label.set_label(
            datetime.fromtimestamp(self.latest_timestamp).strftime("%H:%M")
        )
        if top:
            self._sync_icon(top._notification)

    def _top_widget(self) -> NotificationWidget | None:
        return self._widgets[0] if self._widgets else None

    def _sync_icon(self, notification: Notification) -> None:
        source_key = str(notification.id)
        if source_key == self._current_icon_source:
            return
        self._current_icon_source = source_key

        for child in self._icon_slot.get_children():
            self._icon_slot.remove(child)

        self._icon_slot.add(_resolve_app_icon(notification, scaled(28)))

    def get_icon(self):
        # cached
        return _resolve_app_icon(self._widgets[0]._notification, scaled(18))

    def _refresh_height(self) -> None:
        if self._exiting or self._entering:
            return  # the exit/enter animation owns the height (live target)
        if self._expanded:
            self.refresh()
        else:
            self.set_max_height(self._compute_collapsed_height())

    def _compute_collapsed_height(self) -> int:
        _, h = self._header.get_preferred_height()
        for widget in self._widgets[:2]:
            h += widget.collapsed_height
        return h

    def _on_header_allocated(self, widget, allocation) -> None:
        h = allocation.height
        if h > 0 and h != self._collapsed_height:
            self._collapsed_height = h
            if not self._expanded and not self.animator.playing:
                # snap, no animation, keeps it in sync at rest
                self.set_max_height(self._compute_collapsed_height())

    def _toggle_expand(self, btn, state: bool | None = None) -> None:
        if self._exiting:
            return
        self._expanded = state if state is not None else not self._expanded
        self._toggle_icon.set_angle(90 if self._expanded else -90)

        if self._expanded:
            self._children_box.remove_style_class("contract")
        else:
            self._children_box.add_style_class("contract")

        for widget in self._widgets:
            self._set_widget_expand_style(widget, self._expanded)

        self.time_revealer.set_reveal_child(not self._expanded)

        for widget in self._widgets:
            widget.set_expanded(self._expanded)

        if not self.get_mapped() or self._entering:
            self._snap_to_state()
            return

        # keep the box at its current height while the content switches state,
        # then measure the real target once the new styles are applied
        self._toggle_generation += 1
        generation = self._toggle_generation
        self.hold()
        self._after_style_flush(lambda: self._start_toggle_animation(generation))

    def _after_style_flush(self, callback) -> None:
        # class changes apply in the layout phase, so wait for the 2nd tick
        ticks = [0]

        def _tick(*_):
            ticks[0] += 1
            if ticks[0] < 2:
                return GLib.SOURCE_CONTINUE
            callback()
            return GLib.SOURCE_REMOVE

        self.add_tick_callback(_tick)

    def _start_toggle_animation(self, generation: int) -> None:
        if generation != self._toggle_generation:
            return  # superseded by a newer toggle

        # live targets: re-measured every frame, so content still settling (the
        # image box's CSS size transition) is followed instead of snapped to at the end
        if self._expanded:
            self.expand(lambda: Box.do_get_preferred_height(self)[1])
        else:
            self.collapse(self._compute_collapsed_height)

        if not self.animator.playing:  # expand()/collapse() was a no-op
            self.release_hold()
            self._snap_to_state()

    def _snap_to_state(self) -> None:
        if self._expanded:
            self._revealed = True
            self.clear_max_height()
        else:
            self._revealed = False
            self.set_max_height(self._compute_collapsed_height())

    def _close_widget_animated(self, widget: NotificationWidget) -> None:
        if widget not in self._widgets or widget.exiting or self._exiting:
            return
        if len(self._widgets) == 1:
            self.animate_out(1, widget._close_notification)
            return

        def _done() -> None:
            if widget in self._widgets:
                widget._close_notification()

        widget.animate_exit(_done)

    def _settled_height(self) -> int:
        if self._expanded:
            return Box.do_get_preferred_height(self)[1]
        return self._compute_collapsed_height()

    def animate_in(self) -> None:
        if self._entering or self._exiting:
            return
        self._entering = True
        self.set_opacity(0.0)
        self._set_gap(0.0)
        self._forced_height = 0
        self.queue_resize()

        def _start(*_) -> bool:
            if not self._entering:
                return False
            if self.get_allocated_width() <= 1:
                return True  # not laid out yet

            estimate = max(self._settled_height(), 1)
            prev = (
                self.animator.duration,
                self.animator.max_overshoot_value,
            )

            def _fade(animator, _pspec) -> None:
                self.set_opacity(max(0.0, min(1.0, animator.value / estimate * 1.5)))
                self._set_gap(animator.value / estimate)

            fade_id = self.animator.connect("notify::value", _fade)

            def _cleanup() -> None:
                self._cancel_enter = None
                self._entering = False
                self.animator.disconnect(fade_id)
                self.animator.duration, self.animator.max_overshoot_value = prev
                self.set_opacity(1.0)
                self._set_gap(1.0)

            def _done() -> None:
                _cleanup()
                self._forced_height = None
                self._snap_to_state()

            self._cancel_enter = _cleanup
            self._revealed = self._expanded
            self.animator.bezier_curve = CubicBezierCurves.EXPRESSIVE
            self.animator.duration = 0.4 * motion_scale()
            self.animator.max_overshoot_value = scaled(8)
            self._animate(0, self._settled_height, _done)
            return False

        self.add_tick_callback(_start)

    def animate_out(self, delay_ms: int, on_done: Callable[[], None]) -> None:
        if self._exiting:
            # already leaving: just get told when it's done
            self._exit_callbacks.append(on_done)
            return
        self._exiting = True
        self._exit_callbacks = [on_done]
        self.queue_resize()  # lets the carousel re-check overflow right away

        def _finish() -> None:
            callbacks, self._exit_callbacks = self._exit_callbacks, []
            for callback in callbacks:
                callback()
            self._exiting = False
            if self._widgets and self.get_parent() is not None:
                # something failed to close: bring the group back
                self.set_opacity(1.0)
                self._set_gap(1.0)
                self._forced_height = None
                self._snap_to_state()

        def _start() -> bool:
            if self._cancel_enter is not None:
                self._cancel_enter()
            height = self.get_allocated_height()
            if height <= 0 or not self.get_mapped():
                _finish()
                return GLib.SOURCE_REMOVE

            def _fade(animator, _pspec) -> None:
                self.set_opacity(
                    max(0.0, min(1.0, animator.value / height * 1.6 - 0.6))
                )
                self._set_gap(animator.value / height)

            fade_id = self.animator.connect("notify::value", _fade)
            prev_duration = self.animator.duration

            def _done() -> None:
                self.animator.disconnect(fade_id)
                self.animator.duration = prev_duration
                _finish()

            self._revealed = False
            self._max_height = height
            self.animator.bezier_curve = CubicBezierCurves.EMPHASIS
            self.animator.duration = 0.32 * motion_scale()
            self._animate(height, 0, _done)
            return GLib.SOURCE_REMOVE

        GLib.timeout_add(max(delay_ms, 1), _start)

    def _set_gap(self, fraction: float) -> None:
        fraction = max(0.0, min(1.0, fraction))
        self.set_margin_top(round(NotificationConfig.SPACING * fraction))

    def _dismiss_all(self, *_) -> None:
        # one header sync + height update at the end instead of one per widget
        self._batch_removing = True
        try:
            for widget in self._widgets[:]:
                try:
                    widget._notification.close()
                except Exception:
                    logger.error("Failed to close notification")
        finally:
            self._batch_removing = False

        if self._widgets:  # some failed to close
            self._sync_header()
            self._refresh_height()

    def _on_widget_destroyed(self, widget: NotificationWidget) -> None:
        self.remove_widget(widget)
