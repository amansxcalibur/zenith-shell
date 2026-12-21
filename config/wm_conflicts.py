import os
import re
import json
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from wm.user_config import get_config_path

I3_DUPLICATE = re.compile(
    r'state mask (0x[0-9a-fA-F]+) with (keysym|keycode) (\S+), command "(.*)"'
)
# Sway accepts these as overrides, so only its debug log mentions them
SWAY_OVERWRITE = re.compile(r"Overwriting binding '(.+?)'.* to `(.*)` from `(.*)`")
X11_MODIFIERS = {
    0x1: "Shift",
    0x4: "Control",
    0x8: "Mod1",
    0x10: "Mod2",
    0x20: "Mod3",
    0x40: "Mod4",
    0x80: "Mod5",
}
# niri lets a later bind replace the same one without a word
NIRI_INCLUDE = re.compile(r'^\s*include\b[^"\n]*"([^"]+)"', re.MULTILINE)
NIRI_BIND = re.compile(r"^([\w+]+)\b[^{]*\{([^}]*)\}?")
NIRI_STRING_OR_COMMENT = re.compile(r'("(?:\\.|[^"\\])*")|//.*')
NIRI_ALIASES = {"control": "ctrl", "win": "super"}
NIRI_MOD_KEY = re.compile(r'^\s*mod-key\s+"([^"]+)"', re.MULTILINE)
HYPRLAND_MODIFIERS = {
    0x1: "SHIFT",
    0x4: "CTRL",
    0x8: "ALT",
    0x40: "SUPER",
}


@dataclass(frozen=True)
class KeybindingConflict:
    key: str
    commands: tuple[str, ...]  # i3 names only the later binding, sway names both


def parse_i3_output(output: str) -> list[KeybindingConflict]:
    conflicts = {}
    for mask, kind, key, command in I3_DUPLICATE.findall(output):
        modifiers = [
            name for bit, name in X11_MODIFIERS.items() if int(mask, 16) & bit
        ]
        name = key if kind == "keysym" else f"keycode {key}"
        conflicts[(mask, kind, key)] = KeybindingConflict(
            "+".join([*modifiers, name]), (command,)
        )
    return list(conflicts.values())


def parse_sway_output(output: str) -> list[KeybindingConflict]:
    conflicts = {}
    for key, new, old in SWAY_OVERWRITE.findall(output):
        conflicts[key] = KeybindingConflict(key, (new, old))
    return list(conflicts.values())


def parse_hyprland_binds(output: str) -> list[KeybindingConflict]:
    try:
        binds = json.loads(output)
    except ValueError:
        return []

    by_key = {}
    for bind in binds:
        key = (bind["modmask"], bind["key"].lower(), bind["submap"], bind["release"])
        command = bind["description"] or bind["dispatcher"]
        by_key.setdefault(key, []).append(command)

    conflicts = []
    for (mask, key, *_), commands in by_key.items():
        # sharing a key is fine in hyprland, unless one of them is ours
        if len(commands) < 2 or not any("zenith" in c for c in commands):
            continue
        modifiers = [name for bit, name in HYPRLAND_MODIFIERS.items() if mask & bit]
        conflicts.append(
            KeybindingConflict("+".join([*modifiers, key]), tuple(commands))
        )
    return conflicts


def _check(command: list[str], env: dict[str, str]) -> str:
    try:
        result = subprocess.run(
            command,
            check=False,  # i3 exits 1 on the conflicts we are looking for
            env=env,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout + result.stderr


def find_wm_conflicts(
    wm: str, config_path: Path | None = None
) -> list[KeybindingConflict]:
    """Conflicts in the config `wm` would load. Nothing from it is executed."""
    if not shutil.which(wm):
        return []

    path_args = ["-c", str(config_path)] if config_path else []
    env = os.environ.copy()
    if wm == "hyprland":
        # a lua config can't be checked without running it
        if config_path or not env.get("HYPRLAND_INSTANCE_SIGNATURE"):
            return []
        return parse_hyprland_binds(_check(["hyprctl", "-j", "binds"], env))
    if wm == "i3":
        return parse_i3_output(_check(["i3", "-C", *path_args], env))
    if wm == "niri":
        return find_niri_conflicts(config_path or get_config_path("niri"))

    # Sway starts a backend even to validate; a headless one works without a session
    for name in ("WAYLAND_DISPLAY", "DISPLAY", "SWAYSOCK", "I3SOCK"):
        env.pop(name, None)
    env.update(WLR_BACKENDS="headless", WLR_RENDERER="pixman")
    with tempfile.TemporaryDirectory() as runtime_dir:
        env["XDG_RUNTIME_DIR"] = runtime_dir
        return parse_sway_output(_check(["sway", "-d", "-C", *path_args], env))


def get_niri_files(path: Path, seen: set[Path]) -> list[Path]:
    path = path.expanduser().resolve()
    if path in seen or "zenith-shell" in path.parts:
        return []
    seen.add(path)
    try:
        text = path.read_text(errors="ignore")
    except OSError:
        return []
    files = [path]
    for include in NIRI_INCLUDE.findall(text):
        files += get_niri_files(path.parent / Path(include).expanduser(), seen)
    return files


def get_niri_mod(config_path: Path) -> str:
    mod = "super"
    for path in get_niri_files(config_path, set()):
        for name in NIRI_MOD_KEY.findall(path.read_text(errors="ignore")):
            mod = NIRI_ALIASES.get(name.lower(), name.lower())
    return mod


def get_niri_binds(text: str, mod: str = "super") -> dict[frozenset[str], tuple[str, str]]:
    binds = {}
    depth = 0
    in_binds = False
    for line in text.splitlines():
        # a // or a brace can also sit in a string
        line = NIRI_STRING_OR_COMMENT.sub(lambda m: m.group(1) or "", line).strip()
        structure = NIRI_STRING_OR_COMMENT.sub("", line)
        if depth == 0 and re.match(r"binds\s*\{", line):
            in_binds = True
        elif in_binds and depth == 1 and (bind := NIRI_BIND.match(line)):
            key, action = bind.groups()
            binds[get_niri_chord(key, mod)] = (key, action.strip().rstrip(";").strip() or "...")
        depth += structure.count("{") - structure.count("}")
        if depth == 0:
            in_binds = False
    return binds


def get_niri_chord(key: str, mod: str = "super") -> frozenset[str]:
    aliases = {**NIRI_ALIASES, "mod": mod}
    parts = (p.lower() for p in key.split("+"))
    return frozenset(aliases.get(p, p) for p in parts)


def find_niri_conflicts(config_path: Path) -> list[KeybindingConflict]:
    data_home = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share"
    ours_path = Path(data_home) / "zenith-shell/wm/niri/keybinds.kdl"
    mod = get_niri_mod(config_path)
    try:
        ours = get_niri_binds(ours_path.read_text(errors="ignore"), mod)
    except OSError:
        return []
    theirs = {}
    for path in get_niri_files(config_path, set()):
        theirs.update(get_niri_binds(path.read_text(errors="ignore"), mod))
    return [
        KeybindingConflict(key, (action, theirs[chord][1]))
        for chord, (key, action) in ours.items()
        if chord in theirs
    ]
