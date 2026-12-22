import json

from fabric.utils.helpers import bulk_connect
from fabric.hyprland.service import HyprlandEvent
from fabric.core.widgets import (
    Workspaces as FabricWorkspaces,
    WorkspaceButton as FabricWorkspaceButton,
)
from fabric.hyprland.widgets import HyprlandActiveWindow as FabricActiveWindow

from services.hyprland import get_hyprland_connection

from .window_events import WindowEventsMixin


def query(name: str):
    return json.loads(get_hyprland_connection().send_command(f"j/{name}").reply)


# fabric's own crashes on named and special workspaces, they have no number
class HyprlandWorkspaces(WindowEventsMixin, FabricWorkspaces):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.connection = get_hyprland_connection()

        bulk_connect(
            self.connection,
            {
                "event::workspacev2": self.on_workspace,
                "event::focusedmonv2": self.on_monitor,
                "event::createworkspacev2": self.on_create_workspace,
                "event::destroyworkspacev2": self.on_destroy_workspace,
                "event::urgent": self.on_urgent,
                "event::openwindow": self.notify_windows_changed,
                "event::closewindow": self.notify_windows_changed,
                "event::movewindowv2": self.notify_windows_changed,
                "event::activewindowv2": self.notify_windows_changed,
                "reconnected": self.sync,
            },
        )
        self.connect("scroll-event", self.do_handle_scroll)

        self.sync()

    def sync(self, *_):
        open_ids = {workspace.get("id") for workspace in query("workspaces")}
        for ws_id in set(self._buttons) - open_ids:
            self.workspace_destroyed(ws_id)
        for ws_id in open_ids:
            self.emit_numbered(self.workspace_created, ws_id)
        self.emit_numbered(self.workspace_activated, query("activeworkspace").get("id"))
        self.notify_windows_changed()

    @staticmethod
    def emit_numbered(signal, ws_id: int | str | None):
        if str(ws_id).isdigit():
            signal(int(ws_id))

    def on_workspace(self, _, event: HyprlandEvent):
        self.emit_numbered(self.workspace_activated, event.data[0])

    def on_monitor(self, _, event: HyprlandEvent):
        self.emit_numbered(self.workspace_activated, event.data[-1])

    def on_create_workspace(self, _, event: HyprlandEvent):
        self.emit_numbered(self.workspace_created, event.data[0])

    def on_destroy_workspace(self, _, event: HyprlandEvent):
        self.emit_numbered(self.workspace_destroyed, event.data[0])

    def on_urgent(self, _, event: HyprlandEvent):
        for client in query("clients"):
            if client["address"] == f"0x{event.data[0]}":
                self.emit_numbered(self.urgent, client["workspace"].get("id"))

    @staticmethod
    def get_workspace_apps() -> dict[int, str]:
        apps = {}
        # most recently focused window wins the workspace
        for client in sorted(query("clients"), key=lambda c: -c["focusHistoryID"]):
            ws_id = client["workspace"].get("id")
            if client.get("class") and ws_id is not None and ws_id > 0:
                apps[ws_id] = client["class"]
        return apps

    def focus_workspace(self, workspace: int | str):
        self.connection.send_command(
            f'dispatch hl.dsp.focus({{ workspace = "{workspace}" }})'
        )

    # override signals from super class
    def do_action_next(self):
        self.focus_workspace("m+1")

    def do_action_previous(self):
        self.focus_workspace("m-1")

    def do_button_clicked(self, button: FabricWorkspaceButton):
        self.focus_workspace(button.id)


class HyprlandActiveWindow(FabricActiveWindow):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.connection.connect("reconnected", lambda *_: self.do_initialize())

    def do_initialize(self):
        window = query("activewindow")
        self.window_activated(window.get("class", ""), window.get("title", ""))

    def on_active_window(self, _, event: HyprlandEvent):
        # titles can have commas
        win_class, *title = event.data
        self.window_activated(win_class, ",".join(title))
