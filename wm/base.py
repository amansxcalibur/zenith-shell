from abc import ABC, abstractmethod
from typing import ClassVar

from wm.keys import Chord, parse_chord


class WindowManager(ABC):
    name: str  # key in wm.detect.BACKENDS
    label: str = ""  # display name
    modifier_names: ClassVar[dict[str, str]] = {}  # ours -> the WM's spelling
    chord_separator = "+"
    can_round_corners = False
    can_blur = False  # for glass mode
    can_blur_on_request = False  # ext-background-effect, how GTK4 asks
    can_show_workspace_apps = False

    def bootstrap(self, runtime: bool = False, can_edit_user_wm_config: bool = False):
        # install/sync only, after that their config is theirs
        if can_edit_user_wm_config:
            self.add_autostart()
        self.write_autostart()
        self.write_keybinds(reload=runtime)
        self.write_general(reload=runtime)
        self.write_theme(reload=runtime)

    @abstractmethod
    def add_autostart(self): ...

    def write_autostart(self):
        pass

    @abstractmethod
    def write_keybinds(self, reload: bool = False): ...

    @abstractmethod
    def write_general(self, reload: bool = False):  # gaps, borders, window rules
        ...

    def write_theme(self, color: str | None = None, reload: bool = False):
        pass

    @abstractmethod
    def reload(self): ...

    # for WMs that don't make room for a side dock on their own
    def set_dock_width(self, width: int):
        pass

    def keep_game_mode_applied(self):
        pass

    @abstractmethod
    def exit_session(self): ...

    # X11 only, wayland pills take the keyboard through layer shell
    def focus_shell_window(self, role: str):
        pass

    def unfocus_shell_window(self):
        pass

    def get_screen_size(self) -> tuple[int, int]:
        from utils.helpers import get_screen_resolution_gdk

        return get_screen_resolution_gdk()

    def get_pointer_position(self, event) -> tuple[float, float]:
        return event.x_root, event.y_root

    def format_chord(self, chord: Chord) -> str:
        names = [self.modifier_names[m] for m in chord.modifiers]
        return self.chord_separator.join([*names, chord.key])

    def translate_keys(self, keys: str, mod: str | None = None) -> str:
        from wm.common import get_shell_mod

        return self.format_chord(parse_chord(keys).with_mod(get_shell_mod(mod)))

    def find_conflicts(self, config_path=None) -> list:
        return []

    def get_corner_radius(self) -> int | None:
        # what every window gets rounded to, None when we don't set it
        from config.config import config

        borders = config.get_node("i3.borders")
        if not self.can_round_corners or not borders.get("enabled"):
            return None
        return borders.get("props.corner_radius")

    @abstractmethod
    def build_workspaces(self, vertical: bool = False): ...

    @abstractmethod
    def build_active_window(self): ...
