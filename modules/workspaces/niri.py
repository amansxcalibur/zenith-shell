from fabric.core.widgets import (
    Workspaces as FabricWorkspaces,
    ActiveWindow as FabricActiveWindow,
    WorkspaceButton as FabricWorkspaceButton,
)

from services.niri import get_niri_connection, query, send_action

from .window_events import WindowEventsMixin

from gi.repository import GLib

WORKSPACE_EVENTS = (
    "workspaces-changed",
    "workspace-activated",
    "workspace-urgency-changed",
    "workspace-active-window-changed",
    "window-opened-or-changed",
    "window-closed",
)
WINDOW_EVENTS = (
    "windows-changed",
    "window-opened-or-changed",
    "window-closed",
    "window-focus-changed",
)
ACTIVE_WINDOW_EVENTS = (
    "windows-changed",
    "window-focus-changed",
    "window-opened-or-changed",
    "window-closed",
)


def get_recency(window: dict) -> tuple[int, int]:
    stamp = window.get("focus_timestamp") or {}
    return stamp.get("secs", 0), stamp.get("nanos", 0)


# niri keeps only used workspaces plus one empty, per output
class NiriWorkspaces(WindowEventsMixin, FabricWorkspaces):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.output = None
        self.shown_ids: set[int] = set()
        self.sync_source = None

        connection = get_niri_connection()
        for event in WORKSPACE_EVENTS:
            connection.connect(f"event::{event}", self.schedule_sync)
        for event in WINDOW_EVENTS:
            connection.connect(f"event::{event}", self.notify_windows_changed)
        self.connect("scroll-event", self.do_handle_scroll)

        self.sync()

    def schedule_sync(self, *_):
        if self.sync_source is None:
            self.sync_source = GLib.idle_add(self.sync)

    def sync(self):
        self.sync_source = None
        workspaces = query("Workspaces") or []
        self.output = next((w["output"] for w in workspaces if w["is_focused"]), None)
        shown = {w["idx"]: w for w in workspaces if w["output"] == self.output}

        for idx in self.shown_ids - set(shown):
            # or it can't light up again when niri brings the number back
            if idx == self._active_workspace:
                self._active_workspace = None
            self.workspace_destroyed(idx)
        for idx in set(shown) - self.shown_ids:
            self.workspace_created(idx)
        self.shown_ids = set(shown)

        for idx, w in shown.items():
            if w["is_active"]:
                self.workspace_activated(idx)
            if button := self._buttons.get(idx):
                button.empty = w["active_window_id"] is None and not w["is_active"]
                if not w["is_active"]:
                    button.urgent = w["is_urgent"]
        return False

    def get_workspace_apps(self) -> dict[int, str]:
        idx_by_id = {
            w["id"]: w["idx"]
            for w in query("Workspaces") or []
            if w["output"] == self.output
        }
        apps = {}
        # most recently focused window wins the workspace
        for window in sorted(query("Windows") or [], key=get_recency):
            idx = idx_by_id.get(window.get("workspace_id"))
            if idx and window.get("app_id"):
                apps[idx] = window["app_id"]
        return apps

    def do_action_next(self):
        send_action("FocusWorkspaceDown")

    def do_action_previous(self):
        send_action("FocusWorkspaceUp")

    def do_button_clicked(self, button: FabricWorkspaceButton):
        send_action("FocusWorkspace", reference={"Index": button.id})


class NiriActiveWindow(FabricActiveWindow):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        connection = get_niri_connection()
        for event in ACTIVE_WINDOW_EVENTS:
            connection.connect(f"event::{event}", self.refresh)
        self.refresh()

    def refresh(self, *_):
        window = query("FocusedWindow") or {}
        self.window_activated(window.get("app_id") or "", window.get("title") or "")
