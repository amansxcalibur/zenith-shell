import re
from pathlib import Path
from loguru import logger
from typing import ClassVar

from config.config import config
from config.info import WM_DIR, CONFIG_FILE
from config.wm_conflicts import find_wm_conflicts
from config.bindings import KeyBinding, WM_KEYBINDINGS
from config.exports.palette import write_if_changed

from .detect import has_autostart
from .legacy import migrate_legacy_hook
from .keys import ChordError, parse_chord
from .user_config import read_config, get_config_path
from .common import get_configured_keybindings, get_shell_mod

# include order
PARTS = ("autostart", "general", "keybinds", "theme")


class WindowManager:
    name: str  # key in wm.detect.BACKENDS
    label: str = ""
    comment: str
    extension: str
    shell_exec: str
    # ours -> the WM's spelling
    modifier_names: ClassVar[dict[str, str]] = {
        "Super": "Super",
        "Alt": "Alt",
        "Ctrl": "Ctrl",
        "Shift": "Shift",
    }
    chord_separator = "+"
    is_detected = True
    can_round_corners = False
    can_use_smart_borders = True
    can_blur = False  # for glass mode
    can_blur_on_request = False  # ext-background-effect
    can_show_workspace_apps = True

    def __init__(self):
        self.config_path = get_config_path(self.name)
        self.config_dir = WM_DIR / self.name
        self.config_entry = self.get_part_path("entry")

    def get_part_path(self, part: str) -> Path:
        return self.config_dir / f"{part}.{self.extension}"

    def bootstrap(self, runtime: bool = False, can_edit_user_wm_config: bool = False):
        # parts first, the include points at them
        self.write_autostart()
        self.write_keybinds(reload=runtime)
        self.write_general(reload=runtime)
        self.write_theme(reload=runtime)
        if can_edit_user_wm_config:
            self.add_autostart()
            # a migration may have removed their own startup line
            self.write_autostart()

    def add_autostart(self):
        line = self.get_include_line()
        if line is None:
            logger.warning(
                "This {} can't include files, copy the files in {} into your config",
                self.label,
                self.config_dir,
            )
            return
        try:
            if not self.ensure_main_config():
                logger.warning(
                    "No {} config at {}, add this line to it yourself: {}",
                    self.label,
                    self.config_path,
                    line,
                )
                return
            if migrate_legacy_hook(self.name, self.config_path, line):
                logger.info("Moved the {} config to {}", self.label, self.config_dir)
            if has_autostart(self.name):
                return
            content = read_config(self.config_path)
            logger.info("Adding {!r} to {}", line, self.config_path)
            suffix = "\n" if content and not content.endswith("\n") else ""
            gap = "\n" if content.strip() else ""
            # in place for dotfiles symlinks, last so ours win
            with open(self.config_path, "a") as f:
                f.write(f"{suffix}{gap}{self.comment} Zenith Shell\n{line}\n")
        except Exception as e:
            logger.warning(
                "Couldn't edit {} ({}), add this line to it yourself: {}",
                self.config_path,
                e,
                line,
            )

    def get_include_line(self) -> str | None:
        raise NotImplementedError

    def ensure_main_config(self) -> bool:
        return self.config_path.exists()

    def write_autostart(self):
        self._write("autostart", self.build_autostart_lines())

    def build_autostart_lines(self) -> list[str]:
        start = self.build_start_line()
        if self._is_shell_started_by_main_config():
            return [f"{self.comment} your config already starts it", f"{self.comment} {start}"]
        return [start]

    def build_start_line(self) -> str:
        raise NotImplementedError

    def _is_shell_started_by_main_config(self) -> bool:
        try:
            text = read_config(self.config_path)
        except OSError:
            return False
        return re.search(self.shell_exec, text, re.MULTILINE) is not None

    def write_keybinds(self, reload: bool = False):
        self._write("keybinds", self.build_keybind_lines(), reload)

    def build_keybind_lines(self) -> list[str]:
        raise NotImplementedError

    def get_keybinds(self) -> list[tuple[str, KeyBinding]]:
        keybinds = []
        taken = set()
        # their keys first, defaults give way
        for b in sorted(get_configured_keybindings(), key=WM_KEYBINDINGS.__contains__):
            if not b.command:
                continue
            try:
                keys = self.translate_keys(b.key)
            except ChordError as e:
                logger.warning("Skipping the {} keybind {!r}: {}", b.action, b.key, e)
                continue
            # niri rejects the whole config over a duplicate
            chord = frozenset(keys.lower().split(self.chord_separator))
            if chord in taken:
                logger.warning("Skipping the {} keybind, {!r} is taken", b.action, b.key)
                continue
            taken.add(chord)
            keybinds.append((keys, b))
        return keybinds

    def translate_keys(self, keys: str, mod: str | None = None) -> str:
        chord = parse_chord(keys).with_mod(get_shell_mod(mod))
        names = [self.modifier_names[m] for m in chord.modifiers]
        return self.chord_separator.join([*names, chord.key])

    def write_general(self, reload: bool = False):
        self._write("general", self.build_general_lines(), reload)

    def build_general_lines(self) -> list[str]:
        raise NotImplementedError

    def write_theme(self, reload: bool = False):
        self._write("theme", self.build_theme_lines(), reload)

    def build_theme_lines(self) -> list[str]:
        raise NotImplementedError

    def _write(self, part: str, lines: list[str], reload: bool = False):
        path = self.get_part_path(part)
        try:
            is_changed = write_if_changed(path, self.build_file(lines))
            self._write_entry()
        except OSError as e:
            logger.error("Failed to write {}: {}", path, e)
            return
        if not is_changed:
            return
        logger.info("Wrote {}", path)
        # reloads drop runtime state like output scale
        if reload:
            self.reload()

    def _write_entry(self):
        parts = [self.get_part_path(part) for part in PARTS]
        # a missing part breaks their whole config on some WMs
        if not all(part.exists() for part in parts):
            return
        text = self.build_file(self.build_entry_lines(parts))
        if write_if_changed(self.config_entry, text):
            logger.info("Wrote {}", self.config_entry)

    def build_entry_lines(self, parts: list[Path]) -> list[str]:
        raise NotImplementedError

    def build_file(self, lines: list[str]) -> str:
        c = self.comment
        header = [
            f"{c} Generated by Zenith Shell. DO NOT EDIT: this file is rewritten on every start.",
            f"{c} Change it in Settings, or override it in your config below the Zenith include.",
            f"{c} Settings live in {CONFIG_FILE}",
        ]
        return "\n".join([*header, "", *lines]) + "\n"

    def reload(self):
        raise NotImplementedError

    # for WMs that don't make room for a side dock on their own
    def set_dock_width(self, width: int):
        pass

    def keep_game_mode_applied(self):
        pass

    def exit_session(self):
        raise NotImplementedError

    # X11 only, wayland pills take the keyboard through layer shell
    def focus_shell_window(self, role: str):
        pass

    def unfocus_shell_window(self):
        pass

    def connect_windows_restacked(self, callback):
        pass

    def get_screen_size(self) -> tuple[int, int]:
        from utils.helpers import get_screen_resolution_gdk

        return get_screen_resolution_gdk()

    def get_pointer_position(self, event) -> tuple[float, float]:
        return event.x_root, event.y_root

    def find_conflicts(self, config_path=None) -> list:
        return find_wm_conflicts(self.name, config_path)

    def get_corner_radius(self) -> int | None:
        borders = config.get_node("wm.borders")
        if not self.can_round_corners or not borders.get("enabled"):
            return None
        return borders.get("props.corner_radius")

    def build_workspaces(self, vertical: bool = False):
        raise NotImplementedError

    def build_active_window(self):
        raise NotImplementedError
