import shutil
import colorsys
from pathlib import Path
from loguru import logger
from typing import ClassVar

from config import namespaces
from config.info import SHELL_NAME
from config.config import config, ConfigNode

from modules.core.bottom.dock.placement import DOCK_THICKNESS

from services.i3 import I3, get_i3_connection

from utils.colors import hex_to_rgb01

from .detect import SHELL_EXEC
from .base import WindowManager
from .common import is_gaps_on, escape_spaces, get_home_path, get_border_color

from gi.repository import GLib  # type: ignore

RESTACK_DELAY_MS = 50
RESTACKING_EVENTS = (
    "workspace::focus",
    "window::new",
    "window::close",
    "window::focus",
    "window::move",
    "window::floating",
    "window::fullscreen_mode",
)


# temporary workaround until my rounded-corners i3 patch is ready and picom shadows work as expected.
def ensure_vibrancy(hex_color: str, min_brightness=0.8, min_saturation=0.5) -> str:
    hex_color = hex_color.lstrip("#")

    r, g, b = hex_to_rgb01(hex_color=hex_color)
    h, s, v = colorsys.rgb_to_hsv(r, g, b)

    new_v = max(v, min_brightness)
    new_s = max(s, min_saturation)

    r, g, b = colorsys.hsv_to_rgb(h, new_s, new_v)
    return f"#{int(r * 255):02x}{int(g * 255):02x}{int(b * 255):02x}"


class I3WM(WindowManager):
    name = "i3"
    label = "i3"
    comment = "#"
    extension = "conf"
    shell_exec = SHELL_EXEC
    modifier_names: ClassVar = {
        "Super": "Mod4",
        "Alt": "Mod1",
        "Ctrl": "Ctrl",
        "Shift": "Shift",
    }
    # until the dock measures itself, 0 when it reserves no room
    dock_width = 0 if config.get("bar.AUTO_HIDE") else DOCK_THICKNESS
    exec_flags = "--no-startup-id"

    def get_include_line(self) -> str:
        return f"include {escape_spaces(get_home_path(self.config_entry))}"

    def ensure_main_config(self) -> bool:
        # theirs replaces the system one, ours alone would lose the basic binds
        if self.config_path.exists():
            return True
        logger.warning(
            "{} config not found at {}. Creating new one.", self.name, self.config_path
        )
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        system_config = Path(f"/etc/{self.name}/config")
        if system_config.is_file():
            shutil.copyfile(system_config, self.config_path)
        else:
            self.config_path.touch()
        return True

    def build_start_line(self) -> str:
        return self._get_exec_line(f"{SHELL_NAME}-shell")

    def _get_exec_line(self, command: str) -> str:
        return " ".join(filter(None, ["exec", self.exec_flags, command]))

    def build_keybind_lines(self) -> list[str]:
        return [
            f"bindsym {keys} {self._get_exec_line(b.command)}"
            for keys, b in self.get_keybinds()
        ]

    def build_general_lines(self) -> list[str]:
        lines = []

        gaps_config: ConfigNode = config.get_node("wm.gaps")
        if gaps_config.get("enabled"):
            is_on = is_gaps_on(gaps_config)
            lines.append("# gaps" if is_on else "# gaps, none in game mode")
            for prop, val in self.get_gaps(gaps_config).items():
                lines.append(f"gaps {prop} {val}px")
            lines.append("")

        lines.extend(self.build_dock_lines(gaps_config))

        border_config = config.get_node("wm.borders")
        if border_config.get("enabled"):
            lines.append("# borders")
            lines.append(
                f"default_border pixel {border_config.get('props.border_width')}"
            )
            lines.append("default_floating_border none")
            lines.append("")

            lines.extend(self.build_border_lines(border_config))

            if border_config.get("props.smart_borders"):
                lines.append("smart_borders on")
                lines.append("")

        lines.extend(self.build_rule_lines())
        lines.extend(self.build_game_mode_lines())
        return lines

    def get_gaps(self, gaps_config: ConfigNode) -> dict[str, int]:
        gaps = gaps_config.get_node("props").get_all()
        return gaps if is_gaps_on(gaps_config) else dict.fromkeys(gaps, 0)

    def build_dock_lines(self, gaps_config: ConfigNode) -> list[str]:
        # sway reserves room through the dock's exclusive zone, i3 only does that
        # for docks at the top or bottom
        if not self._is_dock_room_a_gap():
            return []
        bar_position = config.get("bar.POSITION")
        gap_line = f"gaps {bar_position} {self._get_dock_gap(gaps_config)}px"
        if config.get("bar.AUTO_HIDE"):
            return ["# auto-hiding dock", gap_line, ""]
        return [
            "# side dock",
            gap_line,
            (
                f'for_window [window_role="{namespaces.DOCK}"] '
                "floating enable, sticky enable, border none"
            ),
            "",
        ]

    def _is_dock_room_a_gap(self) -> bool:
        is_side = config.get("bar.POSITION") in ("left", "right")
        return is_side or config.get("bar.AUTO_HIDE")

    def _get_dock_gap(self, gaps_config: ConfigNode) -> int:
        outer = gaps_config.get("props.outer") if is_gaps_on(gaps_config) else 0
        return self.dock_width + (outer or 0)

    def build_border_lines(self, border_config: ConfigNode) -> list[str]:
        return []

    def build_rule_lines(self) -> list[str]:
        return []

    def build_game_mode_lines(self) -> list[str]:
        return []

    def build_theme_lines(self) -> list[str]:
        color = get_border_color()
        if color is None:
            return []
        return [f"client.focused {color} {color} {color} {color}"]

    def build_entry_lines(self, parts: list[Path]) -> list[str]:
        return [f"include {escape_spaces(part)}" for part in parts]

    def reload(self):
        try:
            i3_resp = get_i3_connection().send_command("reload")
            success = all(
                r.get("success", False) for r in i3_resp.reply if isinstance(r, dict)
            )
            if not success:
                logger.error("{} config failed to reload: {}", self.name, i3_resp.reply)
            else:
                logger.info("Reloaded the {} config", self.name)
        except Exception as e:
            logger.error("Error reloading {} config: {}", self.name, e)

    def set_dock_width(self, width: int):
        if width == self.dock_width:
            return
        self.dock_width = width
        if not self._is_dock_room_a_gap():
            return
        self.write_general()
        side = config.get("bar.POSITION")
        gap = self._get_dock_gap(config.get_node("wm.gaps"))
        I3.send_command(f"gaps {side} all set {gap}")

    def exit_session(self):
        I3.send_command("exit")

    def focus_shell_window(self, role: str):
        I3.send_command(f'[window_role="^{role}$"] focus')

    def connect_windows_restacked(self, callback):
        # i3 sends the event before it restacks
        def call_later(*_):
            GLib.timeout_add(RESTACK_DELAY_MS, callback)

        for event in RESTACKING_EVENTS:
            get_i3_connection().connect(f"event::{event}", call_later)

    def unfocus_shell_window(self):
        I3.send_command("focus mode_toggle")

    def get_screen_size(self) -> tuple[int, int]:
        from fabric.i3.service import I3MessageType

        reply = get_i3_connection().send_command("", I3MessageType.GET_OUTPUTS).reply
        active = [
            o for o in reply if o.get("active") and not o["name"].startswith("xroot")
        ]

        if not active:
            raise RuntimeError(f"No active {self.name} outputs")

        max_x = max(o["rect"]["x"] + o["rect"]["width"] for o in active)
        max_y = max(o["rect"]["y"] + o["rect"]["height"] for o in active)

        return max_x, max_y

    def build_workspaces(self, vertical: bool = False):
        from modules.workspaces.i3 import I3IconWorkspaces
        from modules.workspaces.workspaces import Workspaces

        return Workspaces(I3IconWorkspaces, vertical=vertical)

    def build_active_window(self):
        from fabric.i3.widgets import I3ActiveWindow

        from modules.workspaces.workspaces import ActiveWindow

        return ActiveWindow(I3ActiveWindow)
