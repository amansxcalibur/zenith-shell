from __future__ import annotations

from typing import TYPE_CHECKING

from widgets.popup_window.shared_popup_window import SharedPopupWindow

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # type: ignore

if TYPE_CHECKING:
    from .bar import DockBar
    from ..pill import Pill

HIDE_DELAY_MS = 300


class AutoHide:
    def __init__(self, dock: DockBar, pill: Pill):
        self._dock = dock
        self._pill = pill
        self._popup = SharedPopupWindow()
        self._is_pinned = False
        self._hovered: set[Gtk.Window] = set()
        self._hide_source: int | None = None

        for window in (dock, pill):
            window.add_events(
                Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK
            )
            window.connect("enter-notify-event", self._on_crossing, True)
            window.connect("leave-notify-event", self._on_crossing, False)
        pill.stack.get_inner_stack().connect(
            "notify::visible-child", self._on_pill_toggled
        )
        # idle, the pill learns its new position after this btw
        pill.connect("on-drag-end", lambda *_: GLib.idle_add(self._update))
        self._update()

    def toggle_pin(self):
        self._is_pinned = not self._is_pinned
        self._dock.set_room_reserved(self._is_pinned)
        self._update()

    def _on_crossing(self, window: Gtk.Window, event, is_inside: bool) -> bool:
        if event.detail == Gdk.NotifyType.INFERIOR:
            return False
        if is_inside:
            self._hovered.add(window)
        else:
            self._hovered.discard(window)
        self._update()
        return False

    def _on_pill_toggled(self, *_):
        # it shrinks away from the pointer as it closes, that's no hover
        self._hovered.discard(self._pill)
        self._dock.stack_under_pill()
        self._update()

    def _update(self, *_):
        if self._is_needed():
            self._cancel_hide()
            self._dock.set_shown(True)
        elif self._hide_source is None and self._dock.is_shown:
            self._hide_source = GLib.timeout_add(HIDE_DELAY_MS, self._hide_unless_busy)

    def _is_needed(self) -> bool:
        if self._is_pinned or self._dock in self._hovered:
            return True
        return (
            self._pill in self._hovered
            and self._pill.is_seated()
            and not self._pill.is_open()
        )

    def _cancel_hide(self):
        if self._hide_source is not None:
            GLib.source_remove(self._hide_source)
            self._hide_source = None

    def _hide_unless_busy(self) -> bool:
        # a module's popup or a tray menu is still open, ask again later
        if self._popup.get_visible() or Gtk.grab_get_current() is not None:
            return True
        self._hide_source = None
        self._dock.set_shown(False)
        return False
