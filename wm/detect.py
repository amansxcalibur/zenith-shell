import os
import re

from .legacy import has_legacy_config
from .user_config import read_config, write_config, get_config_path

# wm -> (display server, backend class)
BACKENDS = {
    "i3": ("x11", "wm.i3:I3WM"),
    "sway": ("wayland", "wm.sway:SwayWM"),
    "hyprland": ("wayland", "wm.hyprland:HyprlandWM"),
    "niri": ("wayland", "wm.niri:NiriWM"),
}


def detect_session() -> str | None:
    desktop = f"{os.environ.get('XDG_CURRENT_DESKTOP', '')} {os.environ.get('DESKTOP_SESSION', '')}".lower()
    # first, SWAYSOCK can be a leftover
    if "hyprland" in desktop:
        return "hyprland"
    if "niri" in desktop:
        return "niri"
    # sway sets I3SOCK too, so it goes first
    if os.environ.get("SWAYSOCK") or "sway" in desktop:
        return "sway"
    if os.environ.get("I3SOCK") or re.search(r"\bi3\b", desktop):
        return "i3"
    if os.environ.get("NIRI_SOCKET"):
        return "niri"
    return None


SHELL_EXEC = r"^\s*exec\w*\b.*\bzenith-shell\b"
# not the binds, those use hl.dsp
HYPR_SHELL_EXEC = r"""^(?!\s*--).*\bhl\.exec_cmd\(\s*["'][^"']*\bzenith-shell["']"""
NIRI_SHELL_EXEC = r"^\s*spawn(-sh)?-at-startup\b.*\bzenith-shell\b"

# our include line
AUTOSTART_PATTERNS = {
    "i3": r"^\s*include\s.*zenith-shell/wm/i3/entry\.conf",
    "sway": r"^\s*include\s.*zenith-shell/wm/sway/entry\.conf",
    "hyprland": r"^(?!\s*--).*zenith-shell/wm/hyprland/entry\.lua",
    "niri": r"^\s*include\b.*zenith-shell/wm/niri/entry\.kdl",
}


def has_autostart(wm: str) -> bool:
    try:
        text = read_config(get_config_path(wm))
    except OSError:
        return False
    # only our include counts, so legacy installs still get migrated
    return re.search(AUTOSTART_PATTERNS[wm], text, re.MULTILINE) is not None


def remove_autostart(wm: str) -> bool:
    path = get_config_path(wm)
    try:
        text = read_config(path)
    except OSError:
        return False
    comment = r"(?:#|--|//) Zenith Shell"
    # with the blank line we put in front
    pattern = rf"(?:^\n)?(?:^{comment}\n)?(?:{AUTOSTART_PATTERNS[wm]}).*\n?"
    cleaned = re.sub(pattern, "", text, flags=re.MULTILINE)
    if cleaned == text:
        return False
    write_config(path, cleaned)
    return True


def needs_sync(wm: str) -> bool:
    return not has_autostart(wm) or has_legacy_config(wm)


def bootstrap_wm() -> str | None:
    # the installer sets this to write one WM's config from any session (see config.bootstrap)
    return os.environ.get("ZENITH_BOOTSTRAP_WM")
