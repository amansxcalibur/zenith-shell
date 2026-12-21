import re
import json
import math
import shutil
import functools
import subprocess
from pathlib import Path
from loguru import logger

from config.config import config
from config.info import SHELL_NAME
from config.wm_conflicts import get_niri_mod

from services.game_mode import GameModeService

from .detect import NIRI_SHELL_EXEC
from .base import WindowManager
from .common import get_border_color, get_home_path, is_gaps_on

INCLUDE_SINCE = (25, 11)
# blur, optional includes and ~ in their paths
EFFECTS_SINCE = (26, 4)
SYSTEM_CONFIG = Path("/etc/niri/config.kdl")
DEFAULT_CONFIG = Path("/usr/share/doc/niri/default-config.kdl")
MAX_SIZE = 1000


@functools.cache
def get_niri_version() -> tuple[int, ...]:
    try:
        result = subprocess.run(
            ["niri", "--version"],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ()
    match = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", result.stdout)
    return tuple(int(n) for n in match.groups() if n) if match else ()


def has_niri_version(version: tuple[int, ...]) -> bool:
    # an unreadable version is most likely a dev build
    current = get_niri_version()
    return not current or current >= version


def kdl_string(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)


def clamp_size(value: float, minimum: int = 0) -> float:
    # out of range and niri rejects the whole config
    return min(max(value, minimum), MAX_SIZE) if math.isfinite(value) else 0


def indent(lines: list[str]) -> list[str]:
    return [f"    {line}" if line else line for line in lines]


def block(name: str, lines: list[str]) -> list[str]:
    return [f"{name} {{", *indent(lines), "}"]


class NiriWM(WindowManager):
    name = "niri"
    label = "niri"
    comment = "//"
    extension = "kdl"
    shell_exec = NIRI_SHELL_EXEC
    # no glass: niri blurs whole surfaces, shapes need ext-background-effect
    can_blur = False
    can_round_corners = True
    can_use_smart_borders = False

    def get_include_line(self) -> str | None:
        if has_niri_version(EFFECTS_SINCE):
            path = get_home_path(self.config_entry)
            return f"include optional=true {kdl_string(path)}"
        if has_niri_version(INCLUDE_SINCE):
            return f"include {kdl_string(str(self.config_entry))}"
        return None

    def ensure_main_config(self) -> bool:
        if self.config_path.exists():
            return True
        # ours alone would lose the binds they have now
        if not (SYSTEM_CONFIG.is_file() or DEFAULT_CONFIG.is_file()):
            return False
        logger.warning("Creating a new niri config at {}", self.config_path)
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        if SYSTEM_CONFIG.is_file():
            # included, a copy would break its relative includes
            self.config_path.write_text(f"include {kdl_string(str(SYSTEM_CONFIG))}\n")
        else:
            shutil.copyfile(DEFAULT_CONFIG, self.config_path)
        return True

    def build_start_line(self) -> str:
        return f'spawn-at-startup "{SHELL_NAME}-shell"'

    def build_keybind_lines(self) -> list[str]:
        lines = []
        mod = get_niri_mod(self.config_path).title()
        for keys, b in self.get_keybinds():
            # Mod+D and Super+D are two binds to niri, first one wins
            names = keys.split(self.chord_separator)
            if mod in names[:-1]:
                twin = self.chord_separator.join("Mod" if n == mod else n for n in names)
                lines.append(
                    f"{twin} hotkey-overlay-title=null {{ spawn-sh {kdl_string(b.command)}; }}"
                )
            title = f" hotkey-overlay-title={kdl_string(b.title)}" if b.title else ""
            lines.append(f"{keys}{title} {{ spawn-sh {kdl_string(b.command)}; }}")
        return block("binds", lines)

    def build_general_lines(self) -> list[str]:
        # one node per section and file, so game mode goes into the same blocks
        layout = self.build_layout_lines()
        return [
            *(block("layout", layout) + [""] if layout else []),
            *self.build_rule_lines(),
            *self.build_game_mode_lines(),
        ]

    def build_layout_lines(self) -> list[str]:
        lines = []

        gaps = config.get_node("wm.gaps")
        if gaps.get("enabled"):
            is_on = is_gaps_on(gaps)
            inner = clamp_size(gaps.get("props.inner")) if is_on else 0
            outer = clamp_size(gaps.get("props.outer"), -MAX_SIZE) if is_on else 0
            lines += [
                "// gaps" if is_on else "// gaps, none in game mode",
                f"gaps {inner}",
                # niri's gaps reach the screen edges too, struts add the outer part
                f"struts {{ left {outer}; right {outer}; top {outer}; bottom {outer}; }}",
                "",
            ]

        borders = config.get_node("wm.borders")
        if borders.get("enabled"):
            width = clamp_size(borders.get("props.border_width"))
            lines += [
                "// borders, in place of the focus ring",
                "focus-ring { off; }",
                f"border {{ {'on' if width else 'off'}; width {width}; }}",
                "",
            ]

        if GameModeService().is_enabled:
            lines += ["// game mode", "shadow { off; }"]

        return lines[:-1] if lines and not lines[-1] else lines

    def build_rule_lines(self) -> list[str]:
        lines = []

        borders = config.get_node("wm.borders")
        radius = self.get_corner_radius()
        if radius is not None:
            lines += [
                "// rounded corners",
                *block(
                    "window-rule",
                    [f"geometry-corner-radius {clamp_size(radius)}", "clip-to-geometry true"],
                ),
                "",
            ]
        if borders.get("enabled"):
            lines += [
                "// no borders on floating windows",
                *block(
                    "window-rule",
                    ["match is-floating=true", "border { off; }", "focus-ring { off; }"],
                ),
                "",
            ]

        lines += [
            "// floating settings win",
            *block(
                "window-rule",
                [
                    f'match app-id="^{SHELL_NAME}-settings$"',
                    "open-floating true",
                    "border { off; }",
                    "focus-ring { off; }",
                    "shadow { off; }",
                ],
            ),
            "",
            "// floating file choosers",
            *block(
                "window-rule",
                [
                    f'match app-id="^{SHELL_NAME}-core$" title="^Select "',
                    "open-floating true",
                ],
            ),
            "",
        ]
        return lines

    def build_game_mode_lines(self) -> list[str]:
        if not GameModeService().is_enabled:
            return []
        # last, so its rule wins
        return [
            "// game mode",
            "animations { off; }",
            *(["blur { off; }"] if has_niri_version(EFFECTS_SINCE) else []),
            *block(
                "window-rule",
                ["geometry-corner-radius 0", "opacity 1.0", "shadow { off; }"],
            ),
            "",
        ]

    def build_theme_lines(self) -> list[str]:
        color = get_border_color()
        if color is None:
            return []
        active = f"active-color {kdl_string(color)};"
        return block("layout", [f"focus-ring {{ {active} }}", f"border {{ {active} }}"])

    def build_entry_lines(self, parts: list[Path]) -> list[str]:
        return [f"include {kdl_string(str(part))}" for part in parts]

    def reload(self):
        pass  # niri watches its config files

    def exit_session(self):
        from services.niri import send_action

        send_action("Quit", skip_confirmation=True)

    def build_workspaces(self, vertical: bool = False):
        from modules.workspaces.niri import NiriWorkspaces
        from modules.workspaces.workspaces import Workspaces

        return Workspaces(NiriWorkspaces, vertical=vertical, count=0)

    def build_active_window(self):
        from modules.workspaces.niri import NiriActiveWindow
        from modules.workspaces.workspaces import ActiveWindow

        return ActiveWindow(NiriActiveWindow)
