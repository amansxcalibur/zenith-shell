from fabric.i3.service import I3MessageType
from fabric.i3.widgets import I3Workspaces

from config.info import SHELL_NAME

from .window_events import WindowEventsMixin

SHELL_INSTANCE = SHELL_NAME + "-core"

WINDOW_EVENTS = (
    "event::window::new",
    "event::window::close",
    "event::window::move",
    "event::window::focus",
)


class I3IconWorkspaces(WindowEventsMixin, I3Workspaces):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        for event in WINDOW_EVENTS:
            self.connection.connect(event, self.notify_windows_changed)

    def get_workspace_apps(self) -> dict[int, str]:
        reply = self.connection.send_command("", I3MessageType.GET_TREE)
        if not (reply.is_ok and isinstance(reply.reply, dict)):
            return {}

        apps = {}
        for node in find_workspace_nodes(reply.reply):
            if node.get("num", -1) < 0:
                continue
            app = find_first_app(node)
            if app:
                apps[node["num"]] = app
        return apps


def find_workspace_nodes(node: dict):
    if node.get("type") == "workspace":
        yield node
        return
    for child in node.get("nodes", []):
        yield from find_workspace_nodes(child)


def find_first_app(node: dict) -> str | None:
    # sway has app_id, i3 and xwayland windows only have the class
    if node.get("window") or node.get("app_id"):
        props = node.get("window_properties") or {}
        # our own pills are sticky, i3 lists them on every focused workspace
        if props.get("instance") == SHELL_INSTANCE:
            return None
        return node.get("app_id") or props.get("class")
    for child in get_children_by_focus(node):
        app = find_first_app(child)
        if app:
            return app
    return None


def get_children_by_focus(node: dict) -> list[dict]:
    children = [*node.get("nodes", []), *node.get("floating_nodes", [])]
    rank = {con_id: i for i, con_id in enumerate(node.get("focus", []))}
    return sorted(children, key=lambda child: rank.get(child.get("id"), len(rank)))
