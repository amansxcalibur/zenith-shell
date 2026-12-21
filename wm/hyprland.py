import os
import json
import shutil
import subprocess
from pathlib import Path
from loguru import logger
from typing import ClassVar

from fabric.hyprland.service import Hyprland

from config import namespaces
from config.config import config
from config.info import SHELL_NAME

from services.game_mode import GameModeService

from .detect import HYPR_SHELL_EXEC
from .base import WindowManager
from .common import get_border_color, get_home_path

SYSTEM_CONFIG = Path("/usr/share/hypr/hyprland.lua")
def lua_string(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)


class HyprlandWM(WindowManager):
    name = "hyprland"
    label = "Hyprland"
    comment = "--"
    extension = "lua"
    shell_exec = HYPR_SHELL_EXEC
    modifier_names: ClassVar = {
        "Super": "SUPER",
        "Alt": "ALT",
        "Ctrl": "CTRL",
        "Shift": "SHIFT",
    }
    chord_separator = " + "
    can_round_corners = True
    can_blur = True
    can_blur_on_request = True

    def get_include_line(self) -> str:
        path = get_home_path(self.config_entry)
        if path.startswith("~/"):
            path = f'os.getenv("HOME") .. {lua_string(path[1:])}'
        else:
            path = lua_string(path)
        # a missing entry won't break their config
        return f"pcall(dofile, {path})"

    def ensure_main_config(self) -> bool:
        if self.config_path.exists():
            return True
        # a hyprland.lua would shadow it
        if (self.config_path.parent / "hyprland.conf").exists():
            logger.warning("{} only supports hyprland.lua", SHELL_NAME)
            return False
        logger.warning("Creating a new config at {}", self.config_path)
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        if SYSTEM_CONFIG.is_file():
            shutil.copyfile(SYSTEM_CONFIG, self.config_path)
        else:
            self.config_path.touch()
        return True

    def build_start_line(self) -> str:
        return (
            f'hl.on("hyprland.start", function() hl.exec_cmd("{SHELL_NAME}-shell") end)'
        )

    def build_keybind_lines(self) -> list[str]:
        lines = [
            "local function bind(keys, command)",
            "    -- one bad key shouldn't take the rest down",
            "    pcall(hl.bind, keys, hl.dsp.exec_cmd(command), { description = command })",
            "end",
        ]
        for keys, b in self.get_keybinds():
            lines.append(f"bind({lua_string(keys)}, {lua_string(b.command)})")
        return lines

    def build_general_lines(self) -> list[str]:
        return [
            *self.build_rule_lines(),
            *self.build_layout_lines(),
            *self.build_game_mode_lines(),
        ]

    def build_rule_lines(self) -> list[str]:
        from . import glass_mode

        is_glass = glass_mode()
        lines = [
            "-- floating settings win",
            "hl.window_rule({",
            f'    name = "{SHELL_NAME}-settings",',
            f'    match = {{ class = "^{SHELL_NAME}-settings$" }},',
            "    float = true,",
            "    border_size = 0,",
            "    no_shadow = true,",
            f"    no_blur = {'false' if is_glass else 'true'},",
            "})",
            "",
            "-- floating file choosers",
            "hl.window_rule({",
            f'    name = "{SHELL_NAME}-file-choosers",',
            f'    match = {{ class = "^{SHELL_NAME}-core$", title = "^Select .*" }},',
            "    float = true,",
            "    no_shadow = true,",
            "})",
            "",
            "-- the shell animates its own surfaces",
            (
                f'hl.layer_rule({{ name = "{SHELL_NAME}-layers", '
                f'match = {{ namespace = "^{SHELL_NAME}-.*" }}, no_anim = true }})'
            ),
            "",
            "-- or the old wallpaper fades out on top of the new one",
            (
                f'hl.layer_rule({{ name = "{SHELL_NAME}-wallpaper", '
                'match = { namespace = "^wallpaper$" }, no_anim = true })'
            ),
            "",
        ]
        if not is_glass:
            return lines

        layers = "|".join(namespaces.GLASS_LAYERS)
        return [
            *lines,
            "-- glass mode",
            'if not hl.get_config("decoration.blur.enabled") then',
            "    -- keep it to the shell",
            (
                f'    hl.window_rule({{ name = "{SHELL_NAME}-only-blur", '
                f'match = {{ class = "negative:^{SHELL_NAME}-.*" }}, no_blur = true }})'
            ),
            "end",
            "hl.config({ decoration = { blur = {",
            "    enabled = true,",
            "    size = 8,",
            "    passes = 2,",
            "    noise = 0.02,",
            "    vibrancy = 0.15,",
            "} } })",
            "hl.layer_rule({",
            f'    name = "{SHELL_NAME}-glass",',
            f'    match = {{ namespace = "^({layers})$" }},',
            "    blur = true,",
            "    ignore_alpha = 0.05,",
            "})",
            "",
        ]

    def build_layout_lines(self) -> list[str]:
        lines = []

        gaps = config.get_node("wm.gaps")
        if gaps.get("enabled"):
            inner, outer = gaps.get("props.inner"), gaps.get("props.outer")
            lines += [
                "-- gaps",
                # gaps_in counts once per neighbour
                (
                    f"hl.config({{ general = {{ gaps_in = {inner // 2}, "
                    f"gaps_out = {outer + inner} }} }})"
                ),
                "",
            ]

        borders = config.get_node("wm.borders")
        if borders.get("enabled"):
            lines += [
                "-- borders",
                "hl.config({",
                f"    general = {{ border_size = {borders.get('props.border_width')} }},",
                f"    decoration = {{ rounding = {borders.get('props.corner_radius')} }},",
                "})",
                (
                    f'hl.window_rule({{ name = "{SHELL_NAME}-floating", '
                    "match = { float = true }, border_size = 0 })"
                ),
            ]
            if borders.get("props.smart_borders"):
                lines.append(
                    f'hl.window_rule({{ name = "{SHELL_NAME}-smart-borders", '
                    'match = { float = false, workspace = "w[tv1]" }, border_size = 0 })'
                )
            lines.append("")

        return lines

    @staticmethod
    def build_game_mode_lines() -> list[str]:
        if not GameModeService().is_enabled:
            return []
        # last, so it wins over glass
        return [
            "-- game mode",
            "hl.config({",
            "    animations = { enabled = false },",
            "    general = { gaps_in = 0, gaps_out = 0 },",
            "    decoration = {",
            "        rounding = 0,",
            "        blur = { enabled = false },",
            "        shadow = { enabled = false },",
            "        active_opacity = 1.0,",
            "        inactive_opacity = 1.0,",
            "        fullscreen_opacity = 1.0,",
            "    },",
            "})",
            'if hl.get_config("general.border_size") > 1 then',
            "    hl.config({ general = { border_size = 1 } })",
            "end",
            "",
        ]

    def build_theme_lines(self) -> list[str]:
        color = get_border_color()
        if color is None:
            return []
        return [f'hl.config({{ general = {{ col = {{ active_border = "{color}" }} }} }})']

    def build_entry_lines(self, parts: list[Path]) -> list[str]:
        # one by one, a broken part spares the others
        return [f"pcall(dofile, {lua_string(str(part))})" for part in parts]

    def reload(self):
        # the installer writes from other sessions too
        if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
            Hyprland.send_command("reload config-only")

    def exit_session(self):
        if shutil.which("hyprshutdown"):
            subprocess.Popen(["hyprshutdown"], start_new_session=True)
            return
        Hyprland.send_command("dispatch hl.dsp.exit()")

    def get_pointer_position(self, event) -> tuple[float, float]:
        # the event's own shifts as the pill moves
        pos = json.loads(Hyprland.send_command("j/cursorpos").reply)
        return pos["x"], pos["y"]

    def build_workspaces(self, vertical: bool = False):
        from modules.workspaces.workspaces import Workspaces
        from modules.workspaces.hyprland import HyprlandWorkspaces

        return Workspaces(HyprlandWorkspaces, vertical=vertical)

    def build_active_window(self):
        from modules.workspaces.workspaces import ActiveWindow
        from modules.workspaces.hyprland import HyprlandActiveWindow

        return ActiveWindow(HyprlandActiveWindow)
