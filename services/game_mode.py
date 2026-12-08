from pathlib import Path

from fabric.core.service import Service, Signal

from config.info import CACHE_DIR

from gi.repository import GLib, Gtk  # type: ignore

STATE_FILE = Path(CACHE_DIR) / "game_mode"


class GameModeService(Service):
    # only singletons in this house
    _instance = None

    @Signal
    def changed(self, is_enabled: bool) -> None: ...

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self):
        if getattr(self, "_initialized", False):
            return
        super().__init__()
        self._initialized = True
        self.is_enabled = get_saved_state()
        self._had_gtk_animations = True
        if self.is_enabled:
            # Gtk.Settings needs the display, which may not be up yet
            GLib.idle_add(self._set_gtk_animations, True)

    def toggle(self):
        self.set_enabled(not self.is_enabled)

    def set_enabled(self, is_enabled: bool):
        if is_enabled == self.is_enabled:
            return
        self.is_enabled = is_enabled
        save_state(is_enabled)
        self._set_gtk_animations(is_enabled)
        self._write_wm_config()
        # emit
        self.changed(is_enabled)

    def _set_gtk_animations(self, is_enabled: bool) -> bool:
        settings = Gtk.Settings.get_default()
        if settings is None:
            return False  # no display from a tty
        if is_enabled:
            self._had_gtk_animations = settings.props.gtk_enable_animations
            settings.props.gtk_enable_animations = False
        else:
            settings.props.gtk_enable_animations = self._had_gtk_animations
        return False

    @staticmethod
    def _write_wm_config():
        from wm import get_wm

        get_wm().write_general(reload=True)


def get_saved_state() -> bool:
    try:
        return STATE_FILE.read_text().strip() == "on"
    except OSError:
        return False


def save_state(is_enabled: bool):
    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        STATE_FILE.write_text("on" if is_enabled else "off")
    except OSError:
        pass
