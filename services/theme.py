import os
import json
import shlex
import shutil
import signal
import functools
from enum import StrEnum
from pathlib import Path
from loguru import logger
from string import Template

from fabric.core.service import Service, Signal, Property
from fabric.utils.helpers import exec_shell_command_async, monitor_file

from config.config import config
from config.exports.palette import CSS_COMMENT
from config.exports.foot import write_foot_theme
from config.exports.gtk import get_export_path, write_gtk_themes
from config.info import CACHE_DIR, CONFIG_DIR, ROOT_DIR, THEMES_DIR

from wm import can_blur_gtk_apps, glass_mode

from gi.repository import Gio, GLib  # type: ignore

CUSTOM_THEMES_DIR = Path(THEMES_DIR)
CATPPUCCIN_DIR = Path(CONFIG_DIR) / "catppuccin"
CATPPUCCIN_ACCENTS = (
    "rosewater",
    "flamingo",
    "pink",
    "mauve",
    "red",
    "maroon",
    "peach",
    "yellow",
    "green",
    "teal",
    "sky",
    "sapphire",
    "blue",
    "lavender",
)
INTERFACE_SCHEMA = "org.gnome.desktop.interface"
PORTAL_GTK_NAME = "org.freedesktop.impl.portal.desktop.gtk"
PORTAL_REQUEST_PATH = "/org/freedesktop/portal/desktop/request"
GTK3_USER_CSS = Path(GLib.get_user_config_dir()) / "gtk-3.0" / "gtk.css"


class ThemeMode(StrEnum):
    LIGHT = "light"
    DARK = "dark"


class ColorSource(StrEnum):
    MATUGEN = "matugen"
    CATPPUCCIN = "catppuccin"
    CUSTOM = "custom"


def get_custom_colors_path(theme: str, mode: ThemeMode) -> Path:
    return CUSTOM_THEMES_DIR / theme / f"{mode.value}.css"


def has_custom_colors(theme: str) -> bool:
    try:
        return any(get_custom_colors_path(theme, mode).is_file() for mode in ThemeMode)
    except OSError as e:
        logger.warning(f"Couldn't read the {theme} theme: {e}")
        return False


@functools.cache
def get_custom_themes() -> tuple[str, ...]:
    if not CUSTOM_THEMES_DIR.is_dir():
        return ()
    try:
        names = os.listdir(CUSTOM_THEMES_DIR)
    except OSError as e:
        logger.warning(f"Couldn't list {CUSTOM_THEMES_DIR}: {e}")
        return ()
    return tuple(sorted(filter(has_custom_colors, names), key=str.casefold))


def get_generated_colors_path(mode: ThemeMode) -> Path:
    return ROOT_DIR / "data" / "shell" / f"colors.{mode.value}.css"


# installs from before data/shell keep their wallpaper colors
def move_legacy_generated_colors():
    for mode in ThemeMode:
        legacy = ROOT_DIR / "data" / f"colors.{mode.value}.css"
        path = get_generated_colors_path(mode)
        if legacy.exists() and not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            os.replace(legacy, path)


@functools.cache
def get_catppuccin_palettes() -> dict[str, dict[str, str]]:
    return json.loads((CATPPUCCIN_DIR / "palettes.json").read_text())


@functools.cache
def get_interface_settings() -> Gio.Settings | None:
    schemas = Gio.SettingsSchemaSource.get_default()
    if schemas is None or schemas.lookup(INTERFACE_SCHEMA, True) is None:
        return None
    return Gio.Settings.new(INTERFACE_SCHEMA)


def set_color_scheme(mode: ThemeMode):
    settings = get_interface_settings()
    scheme = f"prefer-{mode.value}"
    if settings is not None and settings.get_string("color-scheme") != scheme:
        settings.set_string("color-scheme", scheme)


def is_gtk3_export_imported() -> bool:
    try:
        css = CSS_COMMENT.sub("", GTK3_USER_CSS.read_text())
    except OSError:
        return False
    return str(get_export_path(3)) in css


# the portal keeps a request object per open dialog, gone once it closes
def check_file_chooser_open(on_checked):
    def on_introspected(connection: Gio.DBusConnection, result):
        try:
            xml = connection.call_finish(result).unpack()[0]
        except GLib.Error:
            xml = ""
        on_checked("<node name=" in xml)

    Gio.bus_get_sync(Gio.BusType.SESSION).call(
        PORTAL_GTK_NAME,
        PORTAL_REQUEST_PATH,
        "org.freedesktop.DBus.Introspectable",
        "Introspect",
        None,
        GLib.VariantType("(s)"),
        Gio.DBusCallFlags.NO_AUTO_START,
        2000,
        None,
        on_introspected,
    )


def restart_file_chooser_portal():
    watch_id = None
    was_running = False

    def on_pid(connection: Gio.DBusConnection, result):
        try:
            os.kill(connection.call_finish(result).unpack()[0], signal.SIGTERM)
        except (GLib.Error, OSError) as e:
            Gio.bus_unwatch_name(watch_id)
            logger.warning(f"Couldn't restart the file chooser portal: {e}")

    # the bus knows its exact pid, so nothing with a similar name gets killed
    def on_appeared(connection: Gio.DBusConnection, _name, owner: str):
        nonlocal was_running
        was_running = True
        connection.call(
            "org.freedesktop.DBus",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus",
            "GetConnectionUnixProcessID",
            GLib.Variant("(s)", (owner,)),
            GLib.VariantType("(u)"),
            Gio.DBusCallFlags.NONE,
            -1,
            None,
            on_pid,
        )

    # start it again instead of waiting for the next pick
    def on_vanished(connection: Gio.DBusConnection | None, _name):
        Gio.bus_unwatch_name(watch_id)
        if not was_running or connection is None:
            return
        connection.call(
            PORTAL_GTK_NAME,
            "/org/freedesktop/portal/desktop",
            "org.freedesktop.DBus.Peer",
            "Ping",
            None,
            None,
            Gio.DBusCallFlags.NONE,
            -1,
            None,
            None,
        )

    watch_id = Gio.bus_watch_name(
        Gio.BusType.SESSION,
        PORTAL_GTK_NAME,
        Gio.BusNameWatcherFlags.NONE,
        on_appeared,
        on_vanished,
    )


class ThemeService(Service):
    _instance = None

    @Signal
    def colors_changed(self) -> None: ...

    @Signal
    def theme_changed(self, mode: object) -> None: ...

    @Property(object, "readwrite")
    def theme(self) -> ThemeMode:
        return self._theme

    @theme.setter
    def theme(self, value: ThemeMode):
        if self._theme == value:
            return

        if self._apply(value):
            self._theme = value
            self.theme_config.set("mode", value.value)
            logger.info(f"Theme mode: {value.value}")
            self.emit("theme-changed", value)

    def __new__(cls, *args, **kwargs):
        if cls._instance is None:
            cls._instance = super().__new__(cls, *args, **kwargs)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if getattr(self, "_initialized", False):
            return

        super().__init__()

        self._matugen_proc = None
        self._is_portal_restart_pending = False
        self._custom_monitor = None
        self.theme_config = config.get_node("theme")
        theme_val = self.theme_config.get("mode")

        self._theme = (
            ThemeMode(theme_val)
            if theme_val in [ThemeMode.LIGHT, ThemeMode.DARK]
            else ThemeMode.DARK
        )

        source = self.theme_config.get("source")
        self.source = (
            ColorSource(source) if source in list(ColorSource) else ColorSource.MATUGEN
        )
        flavor = self.theme_config.get("flavor")
        self.flavor = flavor if flavor in get_catppuccin_palettes() else "mocha"
        accent = self.theme_config.get("accent")
        self.accent = accent if accent in CATPPUCCIN_ACCENTS else "mauve"
        themes = get_custom_themes()
        custom_theme = self.theme_config.get("custom_theme")
        self.custom_theme = (
            custom_theme if custom_theme in themes else next(iter(themes), "")
        )

        self._watch_custom_colors()
        move_legacy_generated_colors()
        self._apply(self._theme)
        self._initialized = True

    def set_source(self, source: ColorSource):
        if source == self.source:
            return
        self.source = source
        self.theme_config.set("source", source.value)
        logger.info(f"Color source: {source.value}")
        self._watch_custom_colors()
        self._apply(self._theme)

    def set_flavor(self, flavor: str):
        if flavor == self.flavor or flavor not in get_catppuccin_palettes():
            return
        self.flavor = flavor
        self.theme_config.set("flavor", flavor)
        if self.source == ColorSource.CATPPUCCIN:
            self._apply(self._theme)

    def set_accent(self, accent: str):
        if accent == self.accent or accent not in CATPPUCCIN_ACCENTS:
            return
        self.accent = accent
        self.theme_config.set("accent", accent)
        if self.source == ColorSource.CATPPUCCIN:
            self._apply(self._theme)

    def set_custom_theme(self, theme: str):
        if theme == self.custom_theme or theme not in get_custom_themes():
            return
        self.custom_theme = theme
        self.theme_config.set("custom_theme", theme)
        if self.source == ColorSource.CUSTOM:
            logger.info(f"Custom theme: {theme}")
            self._watch_custom_colors()
            self._apply(self._theme)

    def get_catppuccin_palette(self, mode: ThemeMode | None = None) -> dict[str, str]:
        mode = mode or self._theme
        palettes = get_catppuccin_palettes()
        return palettes["latte" if mode == ThemeMode.LIGHT else self.flavor]

    def _watch_custom_colors(self):
        if self._custom_monitor is not None:
            self._custom_monitor.cancel()
            self._custom_monitor = None
        if self.source == ColorSource.CUSTOM and self.custom_theme:
            self._custom_monitor = monitor_file(
                str(CUSTOM_THEMES_DIR / self.custom_theme),
                self._on_custom_colors_changed,
                flags="watch-moves",
            )

    def _on_custom_colors_changed(self, _monitor, file, other_file, event):
        if event not in (
            Gio.FileMonitorEvent.CHANGES_DONE_HINT,
            Gio.FileMonitorEvent.CREATED,
            Gio.FileMonitorEvent.MOVED_IN,
            Gio.FileMonitorEvent.RENAMED,
        ):
            return
        # editors that save through a temp file report the real name as other_file
        name = (other_file or file).get_basename()
        if name == f"{self._theme.value}.css":
            self._apply(self._theme)

    def _render_catppuccin(self, mode: ThemeMode) -> Path:
        palette = self.get_catppuccin_palette(mode)
        template_path = CATPPUCCIN_DIR / "templates" / f"colors.{mode.value}.css"
        template = Template(template_path.read_text())
        out = Path(CACHE_DIR) / "catppuccin" / f"colors.{mode.value}.css"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(template.substitute(palette, accent=palette[self.accent]))
        return out

    def _get_source_path(self, mode: ThemeMode, can_warn: bool = True) -> Path:
        if self.source == ColorSource.CATPPUCCIN:
            return self._render_catppuccin(mode)
        if self.source == ColorSource.CUSTOM:
            custom = get_custom_colors_path(self.custom_theme, mode)
            if self.custom_theme and custom.is_file():
                return custom
            if can_warn:
                logger.warning(
                    f"No custom {mode.value} colors in {custom.parent}, using the wallpaper colors"
                )
        return get_generated_colors_path(mode)

    # apps get both modes so they can follow color-scheme on their own
    def _get_both_modes_css(
        self, mode: ThemeMode, source_path: Path
    ) -> tuple[str, str]:
        other = ThemeMode.LIGHT if mode == ThemeMode.DARK else ThemeMode.DARK
        css = {mode: source_path.read_text()}
        try:
            css[other] = self._get_source_path(other, can_warn=False).read_text()
        except OSError:
            # a theme with only one mode still gets exported, just for both
            css[other] = css[mode]
        return css[ThemeMode.DARK], css[ThemeMode.LIGHT]

    def _export_app_themes(self, mode: ThemeMode, source_path: Path):
        try:
            dark_css, light_css = self._get_both_modes_css(mode, source_path)
        except Exception as e:
            logger.warning(f"Couldn't read the colors to export to other apps: {e}")
            return
        is_dark = mode == ThemeMode.DARK
        try:
            is_gtk3_changed = write_gtk_themes(
                dark_css, light_css, is_dark, glass_mode(), can_blur_gtk_apps()
            )
            set_color_scheme(mode)
            if is_gtk3_changed and is_gtk3_export_imported():
                self._schedule_portal_restart()
        except Exception as e:
            logger.warning(f"Couldn't export the theme to GTK apps: {e}")
        try:
            write_foot_theme(dark_css, light_css, is_dark)
        except Exception as e:
            logger.warning(f"Couldn't export the theme to foot: {e}")

    def _schedule_portal_restart(self):
        if self._is_portal_restart_pending:
            return
        self._is_portal_restart_pending = True
        # the portal relays color-scheme too, so let that go out first
        GLib.timeout_add_seconds(2, self._restart_portal_when_closed)

    # only dialogs opened after this get the new colors, open ones are left alone
    def _restart_portal_when_closed(self):
        def on_checked(is_open: bool):
            if is_open:
                GLib.timeout_add_seconds(5, self._restart_portal_when_closed)
                return
            self._is_portal_restart_pending = False
            restart_file_chooser_portal()

        check_file_chooser_open(on_checked)
        return False

    def _apply(self, value: ThemeMode) -> bool:
        if not isinstance(value, ThemeMode):
            logger.error(f"Invalid theme mode type: {type(value)}")
            return False

        colors_path = ROOT_DIR / "styles" / "colors.css"
        source_path = self._get_source_path(value)
        temp_path = colors_path.with_suffix(".css.tmp")

        if not source_path.exists():
            logger.error(f"No color cache for mode '{value.value}': {source_path}")
            return False

        try:
            shutil.copy2(source_path, temp_path)
            os.replace(temp_path, colors_path)
            self.emit("colors-changed")
            self._export_app_themes(value, source_path)
            return True
        except Exception as e:
            logger.error(f"Failed to apply theme {value.value}: {e}")
            if temp_path.exists():
                temp_path.unlink()
            return False

    def toggle_theme_mode(self) -> None:
        self.theme = ThemeMode.LIGHT if self.theme == ThemeMode.DARK else ThemeMode.DARK

    def generate_theme(self, image_path: str | Path, scheme: str) -> None:
        matugen_bin = shutil.which("matugen")
        if not matugen_bin:
            logger.error("'matugen' not found.")
            exec_shell_command_async(
                "notify-send -a 'Zenith Theme' 'Theme not updated' '\"matugen\" not found.'"
            )
            return

        image_path_str = str(image_path)
        config_path_str = str(Path(CONFIG_DIR) / "matugen" / "config.toml")

        command = " ".join(
            [
                shlex.quote(matugen_bin),
                "image",
                shlex.quote(image_path_str),
                "-t",
                shlex.quote(scheme),
                "-c",
                shlex.quote(config_path_str),
                "--source-color-index",
                "0",
            ]
        )

        try:
            # cleared first, or stopping it gets logged as a failure
            superseded, self._matugen_proc = self._matugen_proc, None
            if superseded is not None:
                superseded.force_exit()
            process, _ = exec_shell_command_async(command)
            self._matugen_proc = process

            def on_matugen_finish(p, r):
                if p is not self._matugen_proc:
                    logger.debug(
                        f"Discarded superseded matugen run for {image_path_str}"
                    )
                    return
                try:
                    p.wait_check_finish(r)
                    logger.info(
                        f"Generated the {scheme} color scheme from {image_path_str}"
                    )
                    self.theme_config.set(
                        "scheme", scheme
                    )  # set() handles same value skips
                    # kept current for switching back to matugen
                    if self.source == ColorSource.MATUGEN:
                        self._apply(self.theme)
                except Exception as e:
                    logger.error(f"Theme generation failed during execution: {e}")

            process.wait_check_async(None, on_matugen_finish)

        except Exception as e:
            logger.exception(f"Matugen process error: {e}")
