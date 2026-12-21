from fabric.widgets.box import Box
from fabric.core.widgets import (
    ActiveWindow as FabricActiveWindow,
    Workspaces as FabricWorkspaces,
)

from config.config import config

from .window_events import WindowEventsMixin
from .occupied_backdrop import OccupiedBackdrop
from .workspace_button import WorkspaceButton


class Workspaces(Box):
    def __init__(
        self,
        workspaces_class: type[FabricWorkspaces],
        vertical: bool = False,
        count: int = 10,
        **kwargs,
    ):
        super().__init__(
            name="workspaces-container",
            visible=True,
            all_visible=True,
            style_classes="" if not vertical else "vertical",
            orientation="h" if not vertical else "v",
            h_align="fill",
        )

        self.workspaces = workspaces_class(
            name="workspaces",
            orientation="h" if not vertical else "v",
            buttons=[
                WorkspaceButton(
                    id=ws_id,
                )
                for ws_id in range(1, count + 1)
            ],
            # named workspaces are -1 on i3, no button for now
            buttons_factory=lambda ws_id: WorkspaceButton(id=ws_id) if ws_id > 0 else None,
        )
        self.backdrop = OccupiedBackdrop(self.workspaces, self.get_buttons, vertical)
        self.children = (self.backdrop,)

        if config.get("bar.workspace_icons", False) and isinstance(
            self.workspaces, WindowEventsMixin
        ):
            self.add_style_class("with-icons")
            self.workspaces.on_windows_changed = self.show_app_icons
            self.show_app_icons()

    def show_app_icons(self):
        apps = self.workspaces.get_workspace_apps()
        for button in self.get_buttons():
            button.set_app(apps.get(button.id))
        self.backdrop.set_occupied(set(apps))

    def get_buttons(self):
        return [button for _, button in sorted(self.workspaces._buttons.items())]


class ActiveWindow(Box):
    def __init__(self, active_window_class: type[FabricActiveWindow], **kwargs):
        super().__init__(
            name="active-windows",
            visible=True,
            all_visible=True,
            orientation="h",
            h_align="center",
            v_align="center",
            **kwargs,
        )
        self.active_window = active_window_class(name="active-window")
