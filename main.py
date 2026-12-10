import os
import shutil
import setproctitle

from utils.log import setup_logging

setup_logging()

from loguru import logger

from fabric import Application
from fabric.utils import get_relative_path, monitor_file

from config.config import config
from config.info import SHELL_NAME, HOME_DIR, ROOT_DIR, IS_WAYLAND

from modules.corners import Corners
from modules.core.top.bar import TopBar
from modules.core.top.pill import TopPill
from modules.core.bottom.pill import Pill
from modules.wallpaper import WallpaperService
from modules.core.bottom.dock.bar import DockBar
from modules.transient_window import TransientWindow

from services.update_check import UpdateChecker
from services.theme import ThemeMode, ThemeService

from utils.scale import scaled, set_scaled_stylesheet
from utils.helpers import (
    sync_settings_theme,
    raise_layer_windows,
    run_after_next_frame,
)

from wm import get_wm

if IS_WAYLAND:
    from modules.core.bottom.shell_wm_wayland import ShellWindowManager
    from modules.core.top.shell_wm_wayland import ShellTopWindowManager
else:
    from fabric.widgets.x11 import X11Window as Window

    Window.toggle_visibility = lambda self: self.set_visible(not self.is_visible())

    from modules.core.bottom.shell_wm_x11 import ShellWindowManager
    from modules.core.top.shell_wm_x11 import ShellTopWindowManager
    from widgets.overrides import enable_tooltip_transparency

    enable_tooltip_transparency()

from gi.repository import Gio, GLib  # type: ignore


def log_startup():
    from gi.repository import Gdk  # type: ignore  # after fabric picks Gdk 3.0

    wm = get_wm().label.lower()
    display = Gdk.Display.get_default()
    monitors = [
        display.get_monitor(i).get_geometry() for i in range(display.get_n_monitors())
    ]
    logger.info(
        f"Starting {SHELL_NAME} on {wm} ({'Wayland' if IS_WAYLAND else 'X11'}), "
        f"{len(monitors)} monitor(s): "
        + ", ".join(f"{g.width}x{g.height}+{g.x}+{g.y}" for g in monitors)
        + f"; theme mode: {config.get('theme.mode')}"
    )


def normalize_path():
    # for shutil checks and whatnot
    extra_paths = [
        os.path.join(HOME_DIR, ".local/bin"),
        os.path.join(HOME_DIR, ".cargo/bin"),
    ]

    current_path = os.environ.get("PATH", "").split(os.path.pathsep)

    for p in reversed(extra_paths):
        if p not in current_path:
            current_path.insert(0, p)

    os.environ["PATH"] = os.path.pathsep.join(current_path)


# def load_gresources():
#     # Behold over-engineer. All this to load a whopping 10kb worth imgs...
#     # Maybe I should just stick with the css injection.
#     resource_path = get_relative_path("zenith.gresource")

#     if not os.path.exists(resource_path):
#         logger.error(
#             "[Zenith] ERROR: GResource bundle not found:\n"
#             f"  {resource_path}\n\n"
#             "You probably forgot to run:\n"
#             "  glib-compile-resources zenith.gresource.xml\n"
#         )
#         return False

#     resource = Gio.Resource.load(resource_path)
#     Gio.resources_register(resource)
#     return True


if __name__ == "__main__":
    setproctitle.setproctitle(SHELL_NAME + "-shell")
    GLib.set_prgname(SHELL_NAME + "-core")

    normalize_path()
    # load_gresources() # Not pushing resource binaries (until I make an install script)

    config._ensure_directories()
    log_startup()

    # resolve colors fallback
    colors_path = get_relative_path("./styles/colors.css")
    default_path = get_relative_path("./styles/colors.default.css")
    if not os.path.exists(colors_path):
        shutil.copy(default_path, colors_path)

    # set wallpaper and init service
    WallpaperService().initialize()

    # always reload, settings may have written these before the restart
    get_wm().write_autostart()
    get_wm().write_keybinds()
    get_wm().write_general()
    get_wm().write_theme()
    get_wm().reload()
    get_wm().keep_game_mode_applied()

    pill = Pill()
    dockBar = DockBar(pill=pill)
    bottom_window_manager = ShellWindowManager(pill=pill, dockBar=dockBar)

    top_pill = TopPill()
    controls_transient_window = TransientWindow(shell_window=top_pill)
    top_bar = TopBar(pill=top_pill)
    top_window_manager = ShellTopWindowManager(
        pill=top_pill, dockBar=top_bar, main_dock=dockBar
    )

    corners = None
    if config.get("screen_corners.enabled"):
        corners = Corners(scaled(config.get("screen_corners.props.radius")))

    if IS_WAYLAND:
        # the dock shares the top layer, so each time it maps it lands over these
        def keep_dock_underneath(*_):
            run_after_next_frame(dockBar, lambda: raise_layer_windows([pill, corners]))

        dockBar.connect("map", keep_dock_underneath)
        keep_dock_underneath()

    app_kwargs = {
        "pill": pill,
        "dockBar": dockBar,
        "corners": corners,
        "controls_notification": controls_transient_window,
        "open_inspector": False,
    }

    app = Application(SHELL_NAME, **app_kwargs)

    def set_css(monitor_file, file, other_file, event_type):
        # event_name = event_type.value_nick.upper() if hasattr(event_type, 'value_nick') else str(event_type)
        # logger.debug(f"set_css triggered by event: {event_name}")

        # no unnecessary bombardment in this house
        if event_type != Gio.FileMonitorEvent.CHANGES_DONE_HINT:
            return

        set_scaled_stylesheet(
            app,
            get_relative_path("./main.css"),
            # feast on juggad
            exposed_functions={
                "mute_slider_img": lambda: (
                    f"background-image: url('{ROOT_DIR}/icons/mute.png');"
                ),
                "volume_slider_img": lambda: (
                    f"background-image: url('{ROOT_DIR}/icons/volume.png');"
                ),
                "brightness_slider_img": lambda: (
                    f"background-image: url('{ROOT_DIR}/icons/brightness.png');"
                ),
                "mic_slider_img": lambda: (
                    f"background-image: url('{ROOT_DIR}/icons/mic.svg');"
                ),
                "mic_off_slider_img": lambda: (
                    f"background-image: url('{ROOT_DIR}/icons/mic_off.svg');"
                ),
                "mute_slider_img_light": lambda: (
                    f"background-image: url('{ROOT_DIR}/icons/mute_light.png');"
                ),
                "volume_slider_img_light": lambda: (
                    f"background-image: url('{ROOT_DIR}/icons/volume_light.png');"
                ),
                "brightness_slider_img_light": lambda: (
                    f"background-image: url('{ROOT_DIR}/icons/brightness_light.png');"
                ),
                "mic_slider_img_light": lambda: (
                    f"background-image: url('{ROOT_DIR}/icons/mic_light.svg');"
                ),
                "mic_off_slider_img_light": lambda: (
                    f"background-image: url('{ROOT_DIR}/icons/mic_off_light.svg');"
                ),
            },
        )
        get_wm().write_theme(reload=True)  # skips reload if theme hasn't changed

    ThemeService().connect(
        "theme-changed",
        lambda _, mode: sync_settings_theme(mode == ThemeMode.LIGHT),
    )

    app.style_monitor = monitor_file(get_relative_path("./styles"))
    app.style_monitor.connect("changed", set_css)
    set_css(None, None, None, Gio.FileMonitorEvent.CHANGES_DONE_HINT)

    app.update_checker = UpdateChecker()

    logger.info(f"{SHELL_NAME} is ready")
    app.run()
