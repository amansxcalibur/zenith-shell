from modules.tile import ToggleTile
from services.theme import ThemeMode, ThemeService
import icons


class ThemeSwitchTile(ToggleTile):
    ICON = icons.material.contrast

    def __init__(self, **kwargs):
        super().__init__("Dark theme", **kwargs)
        self.service = ThemeService()
        self.service.connect("theme-changed", lambda *_: self.update_visual())
        self.update_visual()

    def update_visual(self):
        self.set_state(self.service.theme == ThemeMode.DARK)

    def handle_state_toggle(self, *_):
        self.service.toggle_theme_mode()
        self.update_visual()
