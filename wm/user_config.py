import os
from pathlib import Path

CONFIG_FILES = {
    "i3": "i3/config",
    "sway": "sway/config",
    "hyprland": "hypr/hyprland.lua",
    "niri": "niri/config.kdl",
}


def get_config_path(wm: str) -> Path:
    config_home = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(config_home) / CONFIG_FILES[wm]


# not every config is utf-8, stray bytes round-trip
def read_config(path: Path) -> str:
    return path.read_text(errors="surrogateescape")


# in place, it may be a dotfiles symlink
def write_config(path: Path, text: str):
    path.write_text(text, errors="surrogateescape")
