import builtins

from loguru import logger

from fabric import Application
from fabric.utils import get_relative_path, monitor_file

from config.info import SHELL_NAME, ROOT_DIR
from utils.log import setup_logging
from utils.scale import set_scaled_stylesheet

from .window import SettingsWindow

from gi.repository import Gio, GLib  # type: ignore


def main():
    import setproctitle

    setup_logging()

    setproctitle.setproctitle(SHELL_NAME + "-settings")
    GLib.set_prgname(SHELL_NAME + "-settings")

    app = Application(f"{SHELL_NAME}-settings", open_inspector=False)

    def load_css(monitor_file, file, other_file, event_type):
        # no unnecessary bombardment in this house
        if event_type != Gio.FileMonitorEvent.CHANGES_DONE_HINT:
            return

        set_scaled_stylesheet(
            app,
            get_relative_path("../main.css"),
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

    app.style_monitor = monitor_file(get_relative_path("../styles"))
    app.style_monitor.connect("changed", load_css)
    load_css(None, None, None, Gio.FileMonitorEvent.CHANGES_DONE_HINT)

    # after the stylesheet, so the fit measures styled sizes
    win = SettingsWindow()
    # `fabric-cli exec` evaluates in the outermost frame's globals, which under
    # `python -m settings` is runpy's, so we gotta expose via builtins to make it visible.
    builtins.settings_window = win
    win.show_all()
    logger.info("Settings opened")
    app.add_window(win)

    app.run()


if __name__ == "__main__":
    main()
