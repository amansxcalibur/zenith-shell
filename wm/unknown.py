from loguru import logger

from fabric.widgets.box import Box
from fabric.core.widgets import Workspaces as FabricWorkspaces

from .base import WindowManager


class NoWMWorkspaces(FabricWorkspaces):
    pass


class UnknownWM(WindowManager):
    name = "unknown"
    label = "Unknown WM"
    is_detected = False
    can_show_workspace_apps = False

    def __init__(self):
        logger.warning("No supported window manager detected, WM features are off")

    def bootstrap(self, runtime: bool = False, can_edit_user_wm_config: bool = False):
        pass

    def write_autostart(self):
        pass

    def write_keybinds(self, reload: bool = False):
        pass

    def write_general(self, reload: bool = False):
        pass

    def write_theme(self, reload: bool = False):
        pass

    def reload(self):
        pass

    def exit_session(self):
        pass

    def build_workspaces(self, vertical: bool = False):
        from modules.workspaces.workspaces import Workspaces

        workspaces = Workspaces(NoWMWorkspaces, vertical=vertical, count=1)
        button = workspaces.get_buttons()[0]
        button.set_tooltip_text("No supported window manager detected")
        workspaces.add_style_class("no-wm")
        return workspaces

    def build_active_window(self):
        # the pill wants something with an .active_window child
        holder = Box()
        holder.active_window = Box()
        return holder
