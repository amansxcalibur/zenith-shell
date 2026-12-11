import os
import re
import json
import shutil
import subprocess
from pathlib import Path
from loguru import logger
from typing import ClassVar

from fabric.hyprland.service import Hyprland

from config import namespaces
from config.config import config
from config.wm_conflicts import find_wm_conflicts
from config.info import CONFIG_FILE, ROOT_DIR, SHELL_NAME

from services.game_mode import GameModeService

from wm.base import WindowManager
from wm.legacy import migrate_hyprland_hooks
from wm.detect import HYPR_SHELL_EXEC, has_autostart
from wm.common import get_configured_keybindings, get_theme_color, write_atomic

SYSTEM_CONFIG = Path("/usr/share/hypr/hyprland.lua")
SYSTEM_MOD = "SUPER"  # the stock config's mainMod
# pcall so deleting zenith.lua doesn't break their config
HOOK = f'pcall(require, "{SHELL_NAME}")'


def get_chord(keys: str) -> set[str]:
    return set(keys.lower().replace(" ", "").split("+"))


def adapt_system_config(text: str, our_keys: list[str]) -> str:
    """Drop the default binds that would fire along with ours."""
    our_chords = [get_chord(keys) for keys in our_keys]
    lines = []
    for line in text.splitlines():
        bind = re.match(r'hl\.bind\(mainMod \.\. " \+ ([^"]+)"', line)
        if bind and get_chord(f"{SYSTEM_MOD}+{bind.group(1)}") in our_chords:
            line = f"-- replaced by {SHELL_NAME}: {line}"
        lines.append(line)
    return "\n".join(lines) + "\n"


class HyprlandWM(WindowManager):
    name = "hyprland"
    label = "Hyprland"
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
    can_show_workspace_apps = True

    def __init__(self):
        self.config_dir = Path.home() / ".config/hypr"
        self.config_path = self.config_dir / "hyprland.lua"
        self.generated_path = self.config_dir / f"{SHELL_NAME}.lua"

    def _ensure_lua_config(self) -> bool:
        if self.config_path.exists():
            return True
        # a hyprland.lua would shadow it
        if (self.config_dir / "hyprland.conf").exists():
            logger.warning("{} only supports hyprland.lua", SHELL_NAME)
            return False
        logger.warning("Creating a new config at {}", self.config_path)
        self.config_dir.mkdir(parents=True, exist_ok=True)
        text = ""
        if SYSTEM_CONFIG.is_file():
            our_keys = [
                self.translate_keys(b.key) for b in get_configured_keybindings()
            ]
            text = adapt_system_config(SYSTEM_CONFIG.read_text(), our_keys)
        self.config_path.write_text(text)
        return True

    def add_autostart(self):
        try:
            if not self._ensure_lua_config():
                return
            if migrate_hyprland_hooks(self.config_path):
                logger.info(
                    "Moved the {} startup into {}", self.name, self.generated_path.name
                )
            # commented out doesn't count, they asked for setup
            if has_autostart(self.name):
                return
            content = self.config_path.read_text()
            logger.info("Adding {!r} to {}", HOOK, self.config_path)
            suffix = "\n" if content and not content.endswith("\n") else ""
            gap = "\n" if content.strip() else ""
            with open(self.config_path, "a") as f:
                f.write(f"{suffix}{gap}-- Zenith Shell\n{HOOK}\n")
        except Exception as e:
            logger.warning(
                "Couldn't edit {} ({}), add this line to it yourself: {}",
                self.config_path,
                e,
                HOOK,
            )

    def _is_shell_started_by_main_config(self) -> bool:
        try:
            text = self.config_path.read_text(errors="ignore")
        except OSError:
            return False
        return re.search(HYPR_SHELL_EXEC, text, re.MULTILINE) is not None

    def build_autostart_lines(self) -> list[str]:
        start = (
            f'hl.on("hyprland.start", function() hl.exec_cmd("{SHELL_NAME}-shell") end)'
        )
        if self._is_shell_started_by_main_config():
            return ["-- your config already starts it", f"-- {start}", ""]
        return ["-- autostart", start, ""]

    def build_keybind_lines(self) -> list[str]:
        lines = [
            "-- keybinds",
            "local function bind(keys, command)",
            "    -- one bad key shouldn't take the rest down",
            "    pcall(hl.bind, keys, hl.dsp.exec_cmd(command), { description = command })",
            "end",
        ]
        for b in get_configured_keybindings():
            keys = json.dumps(self.translate_keys(b.key))
            command = json.dumps(b.command, ensure_ascii=False)
            lines.append(f"bind({keys}, {command})")
        return [*lines, ""]

    def build_general_lines(self) -> list[str]:
        lines = []

        gaps = config.get_node("i3.gaps")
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

        borders = config.get_node("i3.borders")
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

            color = get_theme_color() if borders.get("theme_colors") else None
            if color:
                lines += [
                    "-- theme",
                    (
                        "hl.config({ general = { col = { "
                        f'active_border = "{color}" }} }} }})'
                    ),
                    "",
                ]

        return lines

    def build_rule_lines(self) -> list[str]:
        from wm import glass_mode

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

    def build_config(self) -> str:
        lines = [
            "-- CAUTION: This file has been auto-generated by Zenith Shell.",
            "-- Any manual changes WILL BE OVERWRITTEN on the next startup.",
            "-- Use Settings instead, or edit:",
            f"--   {CONFIG_FILE}",
            f"--   {ROOT_DIR}/wm/hyprland.py",
            "",
            *self.build_autostart_lines(),
            *self.build_keybind_lines(),
            *self.build_rule_lines(),
            *self.build_general_lines(),
            *self.build_game_mode_lines(),
        ]
        return "\n".join(lines)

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

    def _write_config(self):
        try:
            text = self.build_config()
            path = self.generated_path
            if path.exists() and path.read_text() == text:
                return
            path.parent.mkdir(parents=True, exist_ok=True)
            write_atomic(path, text)
            logger.info("Wrote {}", path)
            self.reload()
        except Exception as e:
            logger.error("Failed to generate the {} config: {}", self.name, e)

    def write_keybinds(self, reload: bool = False):
        self._write_config()

    def write_general(self, reload: bool = False):
        self._write_config()

    def write_theme(self, color: str | None = None, reload: bool = False):
        self._write_config()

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

    def find_conflicts(self, config_path=None) -> list:
        return find_wm_conflicts(self.name, config_path)

    def build_workspaces(self, vertical: bool = False):
        from modules.workspaces.workspaces import Workspaces
        from modules.workspaces.hyprland import HyprlandWorkspaces

        return Workspaces(HyprlandWorkspaces, vertical=vertical)

    def build_active_window(self):
        from modules.workspaces.workspaces import ActiveWindow
        from modules.workspaces.hyprland import HyprlandActiveWindow

        return ActiveWindow(HyprlandActiveWindow)
