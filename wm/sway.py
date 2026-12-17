import os

from loguru import logger

from config import namespaces
from config.info import SHELL_NAME

from services.i3 import I3, get_i3_connection
from services.game_mode import GameModeService

from wm.i3 import I3WM

GLASS_BLUR = (
    "blur_passes 2",
    "blur_radius 8",
    "blur_noise 0.02",
    "blur_saturation 1.15",
)
# these stay global even when sent over IPC
GAME_MODE_FX = ("corner_radius 0", "animation_duration_ms 0")
# over IPC these only reach the windows they name, so name them all
GAME_MODE_WINDOW_FX = "blur disable, shadows disable"


class SwayWM(I3WM):
    name = "sway"
    exec_flags = ""

    _swayfx: bool | None = None

    @property
    def is_swayfx(self) -> bool:
        # remembered once the WM answers, asked again if it couldn't
        if self._swayfx is not None:
            return self._swayfx
        from fabric.i3.service import I3MessageType

        try:
            reply = get_i3_connection().send_command("", I3MessageType.GET_VERSION)
        except Exception as e:  # no WM to ask
            logger.debug("Could not query the window manager: {}", e)
            return False
        if not reply.is_ok or not isinstance(reply.reply, dict):
            return False
        self._swayfx = (
            "sway_original_version" in reply.reply
            and reply.reply.get("variant") == "sway"
        )
        return self._swayfx

    @property
    def label(self) -> str:
        return "SwayFX" if self.is_swayfx else "Sway"

    @property
    def can_round_corners(self) -> bool:
        return self.is_swayfx

    @property
    def can_blur(self) -> bool:
        return self.is_swayfx

    def _live(self, command: str):
        # only when we're the running session, not the installer writing it from i3
        if os.environ.get("SWAYSOCK"):
            I3.send_command(command)

    def set_dock_width(self, width: int):
        pass  # the exclusive zone takes care of it

    def unfocus_shell_window(self):
        # clicking a menu makes sway focus the workspace instead of the window
        I3.send_command("focus child")

    def _dock_lines(self, gaps_config) -> list[str]:
        return []

    def _border_lines(self, border_config) -> list[str]:
        radius = border_config.get("props.corner_radius")
        if radius is None or not self.is_swayfx:
            return []
        self._live(f"corner_radius {radius}")
        return ["# swayfx", "# swayfx only", f"corner_radius {radius}", ""]

    def _rule_lines(self) -> list[str]:
        from utils.colors import is_glass_shown

        is_glass = is_glass_shown()
        lines = []
        config_block = [
            "# floating settings win",
            f'for_window [app_id="{SHELL_NAME}-settings"] {{',
            "    floating enable",
            "    border none",
        ]
        if is_glass:
            # no corner_radius here: swayfx only has the global one, and setting
            # it in for_window leaks to every window opened after
            config_block.extend(
                [
                    "    # swayfx only: glass mode",
                    "    shadows disable",
                    "    blur enable",
                ]
            )
        elif self.is_swayfx:
            config_block.extend(
                [
                    "    # swayfx only",
                    "    shadows disable",
                    "    blur disable",
                ]
            )
        config_block.append("}")
        lines.append("\n".join(config_block))
        lines.append("")

        file_choosers = [
            "# floating file choosers",
            f'for_window [app_id="{SHELL_NAME}-core" title="^Select "] {{',
            "    floating enable",
            "    border none",
        ]
        if is_glass:
            file_choosers += ["    shadows disable", "    blur enable"]
        file_choosers.append("}")
        lines.append("\n".join(file_choosers))

        if is_glass:
            # ignore_transparent keeps the blur to what each surface paints, so
            # the dock's holes and the pill's corners stay clear
            lines.append("")
            lines.append("# swayfx only: glass mode")
            for layer in namespaces.GLASS_LAYERS:
                effects = (
                    f'layer_effects "{layer}" '
                    "'blur enable; blur_ignore_transparent enable'"
                )
                lines.append(effects)
                self._live(effects)
            # frosted rather than see-through. swayfx only takes these
            # globally, so windows it blurs get them too; this file is
            # included after conf-swayfx.d, so it wins over the user's values
            for setting in GLASS_BLUR:
                lines.append(setting)
                self._live(setting)
        elif os.environ.get("SWAYSOCK") and self.is_swayfx:
            # the rules above outlive a restart until sway reloads its config
            for layer in namespaces.GLASS_LAYERS:
                I3.send_command(f"layer_effects \"{layer}\" 'blur disable'")

        return lines

    def _game_mode_lines(self) -> list[str]:
        if not GameModeService().is_enabled or not self.is_swayfx:
            return []
        # global, leaving game mode reloads the config to undo them
        return [
            "",
            "# swayfx only: game mode",
            "blur disable",
            "shadows disable",
            *GAME_MODE_FX,
            f"for_window [all] {GAME_MODE_WINDOW_FX}",
        ]

    def keep_game_mode_applied(self):
        if not self.is_swayfx:
            return
        # sway doesn't reload on its own when we write the config at startup
        self._apply_game_mode_live()
        # effects set after our include (like an fx.conf) would win otherwise
        get_i3_connection().connect(
            "event::workspace::reload", lambda *_: self._apply_game_mode_live()
        )

    @staticmethod
    def _apply_game_mode_live():
        if GameModeService().is_enabled:
            for command in (f"[all] {GAME_MODE_WINDOW_FX}", *GAME_MODE_FX):
                I3.send_command(command)
