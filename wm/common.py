from pathlib import Path

from loguru import logger

from config.info import ROOT_DIR
from config.config import config, ConfigNode
from config.bindings import (
    KeyBinding,
    apply_keybinding_overrides,
    WM_KEYBINDINGS,
)

from services.game_mode import GameModeService

from utils.colors import get_css_variable

from .keys import get_mod_choice


def get_shell_mod(value=None) -> str:
    if value is None:
        value = config.get("bindings.mod")
    return get_mod_choice(value)


def get_configured_keybindings() -> list[KeyBinding]:
    try:
        wm_config_node: ConfigNode = config.get_node("bindings.wm")
        overrides = wm_config_node.get_all()
    except AttributeError:
        logger.error("Failed to load wm keybind overrides")
        overrides = {}
    return apply_keybinding_overrides(WM_KEYBINDINGS, overrides)


def get_border_color() -> str | None:
    borders = config.get_node("wm.borders")
    if not borders.get("enabled") or not borders.get("theme_colors"):
        return None
    return get_theme_color()


def get_theme_color() -> str | None:
    colors_css = ROOT_DIR / "styles" / "colors.css"
    if not colors_css.exists():
        return None
    return get_css_variable(str(colors_css), "--primary")


def is_gaps_on(gaps_config: ConfigNode) -> bool:
    return gaps_config.get("enabled") and not GameModeService().is_enabled


def escape_spaces(path) -> str:
    # i3 and sway split include paths like a shell would
    return str(path).replace(" ", "\\ ")


def get_home_path(path: Path) -> str:
    # survives a moved home
    if path.is_relative_to(Path.home()):
        return f"~/{path.relative_to(Path.home())}"
    return str(path)
