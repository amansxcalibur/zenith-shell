import os
import bisect
import shutil
import signal
import subprocess
from pathlib import Path
from loguru import logger
from functools import partial
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from expressive_shapes.shapes import sunny, pill

from fabric.widgets.box import Box
from fabric.widgets.entry import Entry
from fabric.widgets.label import Label
from fabric.widgets.stack import Stack
from fabric.widgets.button import Button
from fabric.widgets.overlay import Overlay
from fabric.widgets.eventbox import EventBox
from fabric.widgets.revealer import Revealer
from fabric.widgets.scrolledwindow import ScrolledWindow
from fabric.core.service import Service, Signal
from fabric.utils.helpers import exec_shell_command_async

import icons

from config.config import config
from widgets.glass_well import glass_file_chooser
from config.info import CACHE_DIR, IS_WAYLAND

from modules.theme.switcher import ThemeSwitcher, ThemeSwitcherSlot

from services.theme import ThemeService

from utils.colors import bind_theme
from utils.helpers import hash_file
from utils.memory import release_free_memory
from utils.file_chooser import fit_to_monitor
from utils.ui_scale import UI_SCALE, scaled, fit_chars, scale_css
from utils.images import run_image_job, run_image_jobs
from utils.lock import (
    generate_lockscreen_image,
    LOCKSCREEN_IMG_FILE,
    LOCKSCREEN_BLURRED_IMG_FILE,
)

from widgets.clipping_box import ClippingBox
from widgets.variable_font_label import Font, VariableFontLabel, VariableIconLabel
from widgets.shapes.expressive.morphing_shapes import InteractiveMorphShape

from wm import glass_mode

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GdkPixbuf, Gtk, GLib, Gio, Gdk  # type: ignore

# paths
WP_CACHE = Path(CACHE_DIR) / "wallpapers"
WP_THUMBS_DIR = WP_CACHE / "thumbs"
WP_PREVIEW_DIR = WP_CACHE / "previews"
WP_HISTORY = Path(CACHE_DIR) / "current_wallpaper.txt"
WP_RECENT = Path(CACHE_DIR) / "recent_wallpapers.txt"
WP_PREVIEW_FILE = WP_PREVIEW_DIR / "low_rez.png"

# how long the old swaybg stays up under the new one while it loads the image
SWAYBG_HANDOVER_MS = 1500

# copying a folder in fires per file, so they go as one batch
CHANGED_FILES_DELAY_MS = 300

IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp")


def ensure_wallpaper_dirs():
    WP_THUMBS_DIR.mkdir(parents=True, exist_ok=True)
    WP_PREVIEW_DIR.mkdir(parents=True, exist_ok=True)


def get_thumbnail_cache_path(file_path: str) -> Path:
    file_hash = hash_file(Path(file_path))
    # no suffix at 100%, so older caches stay valid
    size = "" if UI_SCALE == 1.0 else f"_{WallpaperSelector.IMG_THUMB_SIZE}"
    return WP_THUMBS_DIR / f"{file_hash}{size}.png"


def generate_wallpaper_preview(image_path: str | Path) -> Path | None:
    try:
        ensure_wallpaper_dirs()

        run_image_job("write_preview", image_path, WP_PREVIEW_FILE)
        return WP_PREVIEW_FILE
    except Exception as e:
        logger.error(f"Preview generation failed for {image_path}: {e}")
        return None


def get_session_swaybg_pids() -> list[int]:
    ours = (os.environ.get("XDG_RUNTIME_DIR"), os.environ.get("WAYLAND_DISPLAY"))
    pids = subprocess.run(
        ["pgrep", "-x", "swaybg"], check=False, capture_output=True, text=True
    ).stdout.split()
    session_pids = []
    for pid in pids:
        try:
            environ = Path(f"/proc/{pid}/environ").read_bytes().split(b"\0")
        except OSError:
            continue
        env = dict(
            entry.decode(errors="replace").split("=", 1)
            for entry in environ
            if b"=" in entry
        )
        if (env.get("XDG_RUNTIME_DIR"), env.get("WAYLAND_DISPLAY")) == ours:
            session_pids.append(int(pid))
    return session_pids


def save_wallpaper_history(full_path: str) -> None:
    WP_HISTORY.parent.mkdir(parents=True, exist_ok=True)
    WP_HISTORY.write_bytes(os.fsencode(full_path))


def load_recent_wallpapers() -> list[str]:
    try:
        lines = os.fsdecode(WP_RECENT.read_bytes()).splitlines()
    except OSError:
        return []
    return [path for path in lines if path and os.path.isfile(path)]


def save_recent_wallpapers(paths: list[str]) -> None:
    WP_RECENT.parent.mkdir(parents=True, exist_ok=True)
    WP_RECENT.write_bytes(os.fsencode("\n".join(paths)))


class WallpaperService(Service):
    _instance = None

    # object: gchararray rejects undecodable filenames
    @Signal
    def wallpaper_changed(self, full_path: object, preview_path: str) -> None: ...

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._wallpaper_path = None
            cls._instance._preview_path = None
            cls._instance._initialized = False
            # one worker: restore and pick jobs run strictly in order, so the
            # latest pick's files are always written last
            cls._instance._executor = ThreadPoolExecutor(max_workers=1)
            cls._instance._pick_id = 0
            cls._instance._feh_proc = None
        return cls._instance

    def initialize(self):
        if self._initialized:
            return

        self._initialized = True
        ensure_wallpaper_dirs()

        self._executor.submit(self._restore_state)

    def _restore_state(self):
        if not WP_HISTORY.exists():
            logger.warning("No wallpaper history found")
            return

        try:
            full_path = os.fsdecode(WP_HISTORY.read_bytes()).strip()

            if not full_path or not Path(full_path).exists():
                logger.warning(f"Wallpaper not found: {full_path}")
                return

            # generate preview if it doesn't exist
            preview_path = (
                WP_PREVIEW_FILE
                if WP_PREVIEW_FILE.exists()
                else generate_wallpaper_preview(full_path)
            )

            self.apply_wallpaper(full_path)
            self.set_wallpaper_path(full_path, preview_path)
            logger.debug(f"Restored wallpaper: {full_path}")

        except Exception as e:
            logger.error(f"Failed to initialize wallpaper: {e}")

    def _set_state(self, full_path: str, preview_path: Path | str | None):
        self._wallpaper_path = full_path
        self._preview_path = str(preview_path) if preview_path else None

    def apply_wallpaper(self, full_path: str):
        logger.info(f"Wallpaper: {full_path}")
        if IS_WAYLAND:
            swaybg_bin = shutil.which("swaybg")
            if not swaybg_bin:
                logger.error("'swaybg' binary not found.")
                exec_shell_command_async(
                    "notify-send -a 'Zenith Wallpaper' 'Wallpaper not applied' '\"swaybg\" not found.'"
                )
                return

            old_pids = get_session_swaybg_pids()
            proc = subprocess.Popen(
                [swaybg_bin, "-i", full_path, "-m", "fill"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            if old_pids:
                GLib.timeout_add(
                    SWAYBG_HANDOVER_MS, self._stop_old_swaybg, proc, old_pids
                )
        else:
            feh_bin = shutil.which("feh")
            if not feh_bin:
                logger.error("'feh' binary not found.")
                exec_shell_command_async(
                    "notify-send -a 'Zenith Wallpaper' 'Wallpaper not applied' '\"feh\" not found.'"
                )
                return

            if self._feh_proc is not None:
                self._feh_proc.force_exit()
            self._feh_proc, _ = exec_shell_command_async(
                [feh_bin, "--zoom", "fill", "--bg-fill", full_path]
            )

    @staticmethod
    def _stop_old_swaybg(proc: subprocess.Popen, old_pids: list[int]) -> bool:
        # if the new one failed (a bad image), keep the old wallpaper up
        if proc.poll() is None:
            for pid in old_pids:
                try:
                    os.kill(pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
        return False

    def set_wallpaper_path(self, full_path: str, preview_path: Path | str | None):
        def _commit():
            self._set_state(full_path, preview_path)
            if self._preview_path:
                self.wallpaper_changed(full_path, self._preview_path)
            return False

        GLib.idle_add(_commit)

    def queue_pick(self, *jobs: Callable[[], object]) -> None:
        # latest queue used, stale ones dropped
        self._pick_id += 1
        pick_id = self._pick_id
        for job in jobs:
            self._executor.submit(self._run_if_current, pick_id, job)

    def _run_if_current(self, pick_id: int, job: Callable[[], object]) -> None:
        if pick_id != self._pick_id:
            return
        try:
            job()
        except Exception as e:
            logger.error(f"Wallpaper job failed: {e}")

    def get_wallpaper_path(self) -> str | None:
        return self._wallpaper_path

    def get_preview_path(self) -> str | None:
        return self._preview_path

    def get_lockscreen_image_path(self, blurred: bool = True) -> str | None:
        if blurred:
            return (
                LOCKSCREEN_BLURRED_IMG_FILE
                if LOCKSCREEN_BLURRED_IMG_FILE.exists()
                else None
            )
        return LOCKSCREEN_IMG_FILE if LOCKSCREEN_IMG_FILE.exists() else None


class WallpaperSelector(Box):
    COLUMNS: int = 7
    IMG_THUMB_SIZE: int = scaled(96)
    GRID_SPACING: int = scaled(5)
    # ignores CapsLock, NumLock, etc.
    _CORE_MODS = (
        Gdk.ModifierType.SHIFT_MASK
        | Gdk.ModifierType.CONTROL_MASK
        | Gdk.ModifierType.MOD1_MASK
    )

    def __init__(self, window, **kwargs):
        self._pill = window
        super().__init__(
            name="wallpapers",
            h_expand=False,
            v_expand=False,
            **kwargs,
        )
        self.wallpaper_service = WallpaperService()
        self.theme_service = ThemeService()
        self.executor = ThreadPoolExecutor(max_workers=5)
        self.file_monitor = None
        self._scan_generation = 0
        self._changed_files: set[str] = set()
        self._current_path: str | None = None

        # main thread only. _names is kept sorted and mirrors FlowBox order,
        # so get_children() order == display order.
        self._children: dict[str, Gtk.FlowBoxChild] = {}
        self._names: list[str] = []
        # newest first, current wallpaper included
        self._recent: list[str] = load_recent_wallpapers()
        self._recent_generation = 0

        self._build_viewport()
        self._build_header()
        self._build_dir_chooser()
        self._build_layout()
        self._build_keymap()

        self.show_all()
        self.search_entry.connect("map", lambda *_: self.reset_search())
        self._refresh_dir_state()
        self._rebuild_recent()

    def _build_viewport(self):
        self.viewport = self._build_flowbox()
        self.viewport.set_filter_func(self._filter_func)
        self.recent_box = self._build_flowbox()
        self.recent_box.set_no_show_all(True)
        self.recent_box.set_name("wallpaper-recent-flowbox")

        self.recent_divider = Box(name="wallpaper-recent-divider")
        self.recent_divider.set_no_show_all(True)
        self.grid_box = Box(
            orientation="v",
            children=[self.recent_box, self.recent_divider, self.viewport],
        )
        self._set_recent_visible(False)
        cell = self.IMG_THUMB_SIZE + self.GRID_SPACING
        self.grid_box.set_size_request(self.COLUMNS * cell - self.GRID_SPACING, -1)

        self.scrolled_window = ScrolledWindow(
            name="scrolled-window",
            h_expand=True,
            v_expand=True,
            style_classes="launcher",
            min_content_size=(5, 5),
            max_content_size=(5, 5),
            child=self.grid_box,
            h_scrollbar_policy="never",
        )
        # automatic keeps the scrollbar's width even while it's hidden
        self.scrolled_window.get_vadjustment().connect(
            "changed", self._fit_scrollbar
        )
        self._fit_scrollbar(self.scrolled_window.get_vadjustment())

    def _build_flowbox(self) -> Gtk.FlowBox:
        box = Gtk.FlowBox()
        box.set_name("wallpaper-flowbox")
        box.set_selection_mode(Gtk.SelectionMode.SINGLE)
        box.set_activate_on_single_click(True)
        box.set_column_spacing(self.GRID_SPACING)
        box.set_row_spacing(self.GRID_SPACING)
        box.set_homogeneous(True)
        box.set_max_children_per_line(self.COLUMNS)
        box.set_min_children_per_line(self.COLUMNS)
        box.set_vexpand(False)
        box.set_halign(Gtk.Align.START)
        box.set_valign(Gtk.Align.START)
        box.set_can_focus(False)
        box.connect("child-activated", self.on_wallpaper_selected)
        return box

    def _set_recent_visible(self, visible: bool):
        for widget in (self.recent_box, self.recent_divider):
            widget.set_visible(visible)
        ctx = self.grid_box.get_style_context()
        (ctx.add_class if visible else ctx.remove_class)("sectioned")

    def _fit_scrollbar(self, adjustment: Gtk.Adjustment):
        GLib.idle_add(self._apply_scrollbar_policy, adjustment)

    def _apply_scrollbar_policy(self, adjustment: Gtk.Adjustment) -> bool:
        can_scroll = adjustment.get_upper() > adjustment.get_page_size()
        policy = Gtk.PolicyType.AUTOMATIC if can_scroll else Gtk.PolicyType.EXTERNAL
        if self.scrolled_window.get_policy()[1] != policy:
            self.scrolled_window.set_policy(Gtk.PolicyType.NEVER, policy)
        return False

    def _build_header(self):
        self.search_entry = Entry(
            name="search-entry-walls",
            placeholder="Search Wallpapers",
            h_expand=True,
            style_classes="vertical" if config.VERTICAL else "",
            on_key_press_event=self.on_search_entry_key_press,
        )
        # override gtk entry 150px internal min width
        self.search_entry.set_width_chars(1)
        self.search_entry.set_size_request(scaled(20), -1)
        self.search_entry.props.xalign = 0.5
        self.search_entry.connect("notify::text", self._on_search_changed)

        self.theme_switcher = ThemeSwitcher()
        self.theme_switcher.connect("scheme-picked", self._on_scheme_picked)
        self.theme_switcher.connect("open-changed", self._on_switcher_open_changed)
        self.theme_switcher_slot = ThemeSwitcherSlot(self.theme_switcher)

        self.wall_dir_path_label = Label(
            style=scale_css("color: var(--foreground); font-size: 14px"),
            ellipsization="middle",
            max_chars_width=fit_chars(35),
            h_align="start",
        )
        self.launcher_options_revealer = Revealer(
            child=Box(
                orientation="v",
                style=scale_css("padding: 0 8px;"),
                children=[
                    Label(
                        label="Current folder:",
                        h_align="start",
                        style=scale_css(
                            "color: var(--outline); font-size: 13px; margin-bottom: -4px"
                        ),
                    ),
                    self.wall_dir_path_label,
                ],
            ),
            transition_type="slide-left",
            transition_duration=150,
        )
        open_btn = Button(
            style_classes="launch-mode-btn",
            child=VariableIconLabel(
                icon_text=icons.material.folder_open.symbol(),
                FILL=1,
                style=scale_css("font-size: 20px; color: var(--primary)"),
            ),
            on_clicked=lambda *_: self.prompt_for_dir(),
            tooltip_text="Open directory",
        )
        launch_mode = Box(
            name="launch-mode-box",
            children=[open_btn, self.launcher_options_revealer],
        )
        launch_mode_event_box = EventBox(
            name="launch-mode-event-container", child=launch_mode, events="all"
        )
        launch_mode_event_box.connect("enter-notify-event", self._on_hover_enter)
        launch_mode_event_box.connect("leave-notify-event", self._on_hover_leave)

        close_btn = Button(
            name="close-button",
            child=VariableIconLabel(
                name="close-label", icon_text=icons.material.close.symbol()
            ),
            tooltip_text="Exit",
            on_clicked=lambda *_: self._pill.open(),
        )
        for btn in (open_btn, close_btn):
            self._no_focus(btn)

        self.header_box = Box(
            name="header-box",
            orientation="h",
            h_expand=True,
            spacing=scaled(8),
            children=[
                Box(
                    name="search-container",
                    h_expand=True,
                    spacing=scaled(4),
                    children=[
                        launch_mode_event_box,
                        Box(name="search-container-item-seperator"),
                        self.search_entry,
                    ],
                ),
                self.theme_switcher_slot,
                close_btn,
            ],
        )

    def _build_dir_chooser(self):
        btn = Button(
            style=scale_css("margin: 18px; padding: 52px;"),
            child=VariableIconLabel(
                icon_text=icons.material.add_material.symbol(),
                FILL=0,
                style=scale_css("font-size: 120px; color: var(--on-primary)"),
            ),
            on_clicked=lambda *_: self.prompt_for_dir(),
        )
        self._no_focus(btn)
        shape = InteractiveMorphShape(
            name="wallpaper-dir-shape",
            clip=True,
            shape_start=pill,
            shape_end=sunny,
            child=btn,
        )
        btn.connect("enter-notify-event", shape.play_forward)
        btn.connect("leave-notify-event", shape.play_backward)

        self.dir_chooser = Box(
            h_expand=True,
            h_align="center",
            v_align="center",
            v_expand=True,
            orientation="v",
            children=[
                shape,
                VariableFontLabel(
                    text="Choose Wallpaper Directory",
                    font_family=Font.GOOGLE_SANS_FLEX,
                    style=scale_css("color: var(--foreground); font-size: 20px"),
                ),
            ],
        )

    def _build_layout(self):
        self.stack = Stack(
            v_expand=True,
            children=[self.dir_chooser, self.scrolled_window],
            interpolate_size=True,
        )
        self.stack.set_homogeneous(False)

        shadow = Box(name="wallpaper-overlay")
        # a press anywhere else closes the open panel
        self.switcher_scrim = EventBox(events="button-press")
        self.switcher_scrim.set_no_show_all(True)
        self.switcher_scrim.hide()
        self.switcher_scrim.connect(
            "button-press-event", lambda *_: self.close_switcher()
        )
        self.overlay = Overlay(
            v_expand=True,
            child=Box(
                name="wallpaper-selector",
                spacing=scaled(10),
                orientation="v",
                children=[self.stack, self.header_box],
            ),
            overlays=[shadow, self.switcher_scrim, self.theme_switcher],
        )
        self.overlay.set_overlay_pass_through(shadow, True)

        self.dir_picker_indicator = Box(
            style=scale_css("padding: 20px 30px; color: var(--foreground)"),
            spacing=scaled(8),
            children=[
                VariableIconLabel(icon_text=icons.material.wallpaper.symbol()),
                VariableFontLabel(
                    font_family=Font.GOOGLE_SANS_FLEX,
                    text="Choosing Wallpaper Folder...",
                ),
            ],
        )
        self.view_stack = Stack(
            transition_type="crossfade",
            transition_duration=150,
            children=[self.overlay, self.dir_picker_indicator],
            interpolate_size=True,
        )
        self.view_stack.set_homogeneous(False)
        self.add(self.view_stack)

    def _build_keymap(self):
        binds = config.get("bindings.modules.wallpaper")

        def key(name):
            keyval, mods = Gtk.accelerator_parse(binds[f"wallpaper.{name}"])
            return keyval, int(mods)

        self._keymap = {
            key("scheme_prev"): lambda: self.theme_switcher.cycle_variant(-1),
            key("scheme_next"): lambda: self.theme_switcher.cycle_variant(1),
            key("scheme_open"): self.theme_switcher.toggle_variants,
            key("move_up"): lambda: self._navigate(0, -1),
            key("move_down"): lambda: self._navigate(0, 1),
            key("move_left"): lambda: self._navigate(-1, 0),
            key("move_right"): lambda: self._navigate(1, 0),
            key("activate"): self._activate_selected,
        }

    # the search entry is the only focusable widget here. The dir dialog
    # can still steal focus, so it hands it back via focus_search()

    @staticmethod
    def _no_focus(widget):
        widget.set_can_focus(False)
        if hasattr(widget, "set_focus_on_click"):
            widget.set_focus_on_click(False)

    def focus_search(self):
        entry = self.search_entry
        if entry.get_sensitive() and self.get_mapped():
            # plain grab_focus() selects all text, so the next keystroke
            # would replace the query
            entry.grab_focus_without_selecting()

    def reset_search(self):
        self.search_entry.set_text("")
        self.focus_search()

    def _on_scheme_picked(self, _switcher, scheme: str):
        current = self._current_path or self.wallpaper_service.get_wallpaper_path()
        if current:
            self.theme_service.generate_theme(current, scheme)
        else:
            self.theme_service.theme_config.set("scheme", scheme)

    def _on_switcher_open_changed(self, _switcher, is_open: bool):
        self.switcher_scrim.set_visible(is_open)
        if not is_open:
            self.focus_search()

    def close_switcher(self) -> bool:
        return self.theme_switcher.close()

    def _on_hover_enter(self, widget, event):
        if event.detail != Gdk.NotifyType.INFERIOR:
            self.launcher_options_revealer.set_reveal_child(True)
        return False

    def _on_hover_leave(self, widget, event):
        if event.detail != Gdk.NotifyType.INFERIOR:
            self.launcher_options_revealer.set_reveal_child(False)
        return False

    def set_header_controls_state(self, active: bool):
        opacity = 1.0 if active else 0.5
        for w in (self.search_entry, self.theme_switcher):
            w.set_sensitive(active)
            w.set_opacity(opacity)

    def _set_wall_dir_label(self, path: str | None):
        label = self.wall_dir_path_label
        label.set_label(path or "None")
        label.set_tooltip_text(path if path and len(path) > 35 else None)

    def _refresh_dir_state(self):
        """Single place that syncs UI + monitor + scan with config.WALLPAPERS_DIR."""
        has_dir = os.path.isdir(config.WALLPAPERS_DIR)
        self.stack.set_visible_child(
            self.scrolled_window if has_dir else self.dir_chooser
        )
        self.set_header_controls_state(has_dir)
        self._set_wall_dir_label(str(config.WALLPAPERS_DIR) if has_dir else None)
        if has_dir:
            self.setup_file_monitor()
            self.executor.submit(self._perform_scan_and_clean)

    def prompt_for_dir(self):
        win = self.get_toplevel()
        if not isinstance(win, Gtk.Window):
            logger.error("WallpaperSelector not attached to a Gtk.Window.")
            return

        if IS_WAYLAND:
            self.view_stack.set_visible_child(self.dir_picker_indicator)
        dialog = self._build_dir_dialog(win)
        try:
            # blocking
            response = dialog.run()
            path = dialog.get_filename() if response == Gtk.ResponseType.OK else None
        finally:
            dialog.destroy()
            if IS_WAYLAND:
                self.view_stack.set_visible_child(self.overlay)

        if path:
            config.WALLPAPERS_DIR = path
            self._refresh_dir_state()
            logger.debug(f"New wallpaper directory selected: {path}")
        else:
            logger.debug("Wallpaper directory selection canceled.")
        self.focus_search()

    def _build_dir_dialog(self, parent: Gtk.Window) -> Gtk.FileChooserDialog:
        dialog = Gtk.FileChooserDialog(
            "Select a Directory",
            parent,
            Gtk.FileChooserAction.SELECT_FOLDER,
            use_header_bar=False,
        )
        bind_theme(dialog)  # adds "light", which the filechooser styles key off
        dialog.get_style_context().add_class("file-chooser-dialog")
        if glass_mode():
            glass_file_chooser(dialog)
        if IS_WAYLAND:
            dialog.get_style_context().add_class("wayland")
            fit_to_monitor(dialog, parent)
        dialog.set_visual(dialog.get_screen().get_rgba_visual())  # rounded corners
        for stock, response, extra in (
            (Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, None),
            (Gtk.STOCK_OPEN, Gtk.ResponseType.OK, "bright"),
        ):
            ctx = dialog.add_button(stock, response).get_style_context()
            ctx.add_class("settings-btn")
            if extra:
                ctx.add_class(extra)
        return dialog

    def _clear_wallpapers(self):
        for child in self.viewport.get_children():
            self.viewport.remove(child)
        self._children.clear()
        self._names.clear()
        self.viewport.unselect_all()
        return False

    def _perform_scan_and_clean(self):
        ensure_wallpaper_dirs()

        self._scan_generation += 1
        generation = self._scan_generation
        GLib.idle_add(self._clear_wallpapers)

        try:
            files = sorted(
                f for f in os.listdir(config.WALLPAPERS_DIR) if self._is_image(f)
            )
        except OSError as e:
            logger.error(f"Failed to list wallpapers dir: {e}")
            return

        self._prune_thumbnails(files)
        self._load_thumbnails(files, generation)
        # after the last thumbnail, frees what startup left over
        GLib.idle_add(release_free_memory)

    def _load_thumbnails(self, files: list[str], generation: int):
        """Worker thread. Does all disk IO, hands bytes to the UI thread."""
        sources = [os.path.join(config.WALLPAPERS_DIR, f) for f in files]
        for source, image_bytes in self._read_thumbnails(sources):
            if generation != self._scan_generation:
                return
            GLib.idle_add(
                self._add_thumbnail_to_ui,
                os.path.basename(source),
                image_bytes,
                generation,
            )

    @classmethod
    def _read_thumbnails(cls, sources: list[str]) -> Iterator[tuple[str, bytes]]:
        """Cached ones first, the rest as they get made."""
        missing = {}
        for source in sources:
            try:
                cache = get_thumbnail_cache_path(source)
                if cache.exists():
                    yield source, cache.read_bytes()
                else:
                    missing[source] = cache
            except OSError as e:
                logger.error(f"Thumbnail failed for {source}: {e}")

        side = cls.IMG_THUMB_SIZE
        jobs = {
            source: ("write_thumbnail", source, cache, side, side)
            for source, cache in missing.items()
        }
        for source, error in run_image_jobs(jobs):
            if error:
                logger.error(f"Thumbnail failed for {source}: {error}")
            else:
                yield source, missing[source].read_bytes()

    def _prune_thumbnails(self, files: list[str]):
        """Drop cached thumbnails no file in the current folder or the recent list
        maps to (edited, deleted, or from another folder). The cache key is path + mtime."""
        sources = [os.path.join(config.WALLPAPERS_DIR, f) for f in files]
        keep = set()
        for src in sources + list(self._recent):
            try:
                keep.add(hash_file(Path(src)))
            except OSError:
                continue
        removed = 0
        for thumb in WP_THUMBS_DIR.iterdir():
            # other UI scales' sizes stay, so switching back is instant
            if thumb.stem.split("_")[0] not in keep:
                thumb.unlink(missing_ok=True)
                removed += 1
        if removed:
            logger.debug(f"Pruned {removed} stale wallpaper thumbnails")

    def _add_thumbnail_to_ui(self, file_name, image_bytes, generation):
        if generation != self._scan_generation:
            return False
        pixbuf = self._pixbuf_from_bytes(image_bytes, file_name)
        if pixbuf is None:
            return False

        self._remove_child(file_name)  # file changed on disk: replace, don't duplicate
        full_path = self._full_path(file_name)
        child = self._create_flowbox_child(
            pixbuf, full_path, is_current=self._is_current(full_path)
        )
        # sorted insert: threads finish in arbitrary order
        pos = bisect.bisect(self._names, file_name)
        self._names.insert(pos, file_name)
        self._children[file_name] = child
        self.viewport.insert(child, pos)
        child.show_all()

        self._ensure_selection()
        return False

    @staticmethod
    def _pixbuf_from_bytes(image_bytes: bytes, name: str):
        try:
            stream = Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(image_bytes))
            return GdkPixbuf.Pixbuf.new_from_stream(stream, None)
        except GLib.Error as e:
            logger.error(f"Error creating pixbuf for {name}: {e}")
            return None

    def _remove_child(self, file_name: str):
        child = self._children.pop(file_name, None)
        if child is None:
            return
        self._names.remove(file_name)
        self.viewport.remove(child)

    def _rebuild_recent(self):
        self._recent_generation += 1
        self.executor.submit(
            self._load_recent_thumbnails, list(self._recent), self._recent_generation
        )

    def _load_recent_thumbnails(self, paths: list[str], generation: int):
        thumbnails = dict(self._read_thumbnails(paths))
        loaded = [(path, thumbnails[path]) for path in paths if path in thumbnails]
        GLib.idle_add(self._add_recent_to_ui, loaded, generation)

    def _add_recent_to_ui(self, loaded: list[tuple[str, bytes]], generation: int):
        if generation != self._recent_generation:
            return False
        selected = self._selected_child()
        # a recent pick moves to the front, so the cursor follows it there
        follow = selected.full_path if selected in self._recent_children() else None
        for child in self.recent_box.get_children():
            self.recent_box.remove(child)
        for path, image_bytes in loaded:
            pixbuf = self._pixbuf_from_bytes(image_bytes, path)
            if pixbuf is None:
                continue
            child = self._create_flowbox_child(
                pixbuf, path, is_current=self._is_current(path)
            )
            self.recent_box.add(child)
            child.show_all()
        self._set_recent_visible(bool(loaded) and not self._query())
        match = [c for c in self._recent_children() if c.full_path == follow]
        if match:
            self._select(match[0])
        else:
            self._ensure_selection()
        return False

    def setup_file_monitor(self):
        if not os.path.isdir(config.WALLPAPERS_DIR):
            return
        if self.file_monitor is not None and not self.file_monitor.is_cancelled():
            self.file_monitor.cancel()

        gfile = Gio.File.new_for_path(config.WALLPAPERS_DIR)
        self.file_monitor = gfile.monitor_directory(Gio.FileMonitorFlags.NONE, None)
        self.file_monitor.connect("changed", self.on_directory_changed)

    def on_directory_changed(self, monitor, file, other_file, event_type):
        # runs on the main thread, so widget/state access here is safe
        file_name = file.get_basename()
        if not file_name or not self._is_image(file_name):
            return

        if event_type in (
            Gio.FileMonitorEvent.DELETED,
            Gio.FileMonitorEvent.MOVED_OUT,
        ):
            self._remove_child(file_name)
        elif event_type in (
            Gio.FileMonitorEvent.CHANGES_DONE_HINT,
            Gio.FileMonitorEvent.MOVED_IN,
        ):
            if not self._changed_files:
                GLib.timeout_add(CHANGED_FILES_DELAY_MS, self._load_changed_files)
            self._changed_files.add(file_name)

    def _load_changed_files(self) -> bool:
        files = sorted(self._changed_files)
        self._changed_files.clear()
        self.executor.submit(self._load_thumbnails, files, self._scan_generation)
        return False

    @staticmethod
    def _build_badge() -> Box:
        badge = Box(
            name="badge-container",
            visible=False,
            all_visible=False,
            orientation="v",
            children=[
                Box(name="badge-hole", h_expand=True, v_expand=True),
                VariableFontLabel(
                    name="badge-label",
                    h_expand=True,
                    font_family=Font.GOOGLE_SANS_FLEX,
                    wght=600,
                    text="CURRENT",
                ),
            ],
        )
        badge.set_no_show_all(True)
        badge.set_visible(False)
        return badge

    def _create_flowbox_child(self, pixbuf, full_path, is_current=False):
        image = Gtk.Image.new_from_pixbuf(pixbuf)
        image.set_name("wallpaper-thumbnail")
        badge = self._build_badge()
        badge.set_visible(is_current)

        box = ClippingBox(
            name="wallpaper-thumbnail-clipper",
            children=Overlay(child=image, overlays=badge),
        )
        child = Gtk.FlowBoxChild()
        child.set_name("wallpaper-thumbnail-container")
        child.add(box)
        child.set_can_focus(False)
        child.full_path = full_path
        child.file_name = os.path.basename(full_path)
        child.badge = badge
        return child

    def _query(self) -> str:
        return self.search_entry.get_text().lower()

    def _filter_func(self, child) -> bool:
        return self._query() in child.file_name.lower()

    def _visible_children(self) -> list:
        q = self._query()
        return [c for c in self.viewport.get_children() if q in c.file_name.lower()]

    def _recent_children(self) -> list:
        return self.recent_box.get_children() if self.recent_box.get_visible() else []

    def _nav_children(self) -> list:
        return self._recent_children() + self._visible_children()

    def _selected_child(self):
        for box in (self.recent_box, self.viewport):
            if selected := box.get_selected_children():
                return selected[0]
        return None

    def _on_search_changed(self, entry, *_):
        self.close_switcher()
        # searching is for the whole folder, the recent row just gets in the way
        self._set_recent_visible(
            bool(self.recent_box.get_children()) and not self._query()
        )
        self.arrange_viewport()

    def arrange_viewport(self, *_):
        """Re-filter and select the first match. Filtering hides, never recreates."""
        self.viewport.invalidate_filter()
        nav = self._nav_children()
        if nav:
            self._select(nav[0])
        else:
            self._unselect_all()

    def _ensure_selection(self):
        """Used while thumbnails stream in, so we don't clobber user navigation."""
        if self._selected_child():
            return
        nav = self._nav_children()
        if nav:
            nav[0].get_parent().select_child(nav[0])

    def _unselect_all(self, keep=None):
        for box in (self.recent_box, self.viewport):
            if box is not keep:
                box.unselect_all()

    def _select(self, child):
        box = child.get_parent()
        self._unselect_all(keep=box)
        box.select_child(child)
        self._scroll_to(child)

    def _scroll_to(self, child):
        # scroll via the adjustment, no grab_focus() so focus stays in the entry
        coords = child.translate_coordinates(self.grid_box, 0, 0)
        if coords is None:
            return

        TOP_MARGIN = scaled(12)
        _, y = coords
        self.scrolled_window.get_vadjustment().clamp_page(
            y - TOP_MARGIN, y + child.get_allocated_height()
        )

    def _navigate(self, dx: int, dy: int):
        if panel := self.theme_switcher.open_panel:
            panel.move_cursor(dx, dy)
        else:
            self._move_selection(dx, dy)

    def _move_selection(self, dx: int, dy: int):
        recent, visible = self._recent_children(), self._visible_children()
        nav = recent + visible
        if not nav:
            return
        selected = self._selected_child()
        if selected not in nav:
            self._select(nav[0] if dx + dy > 0 else nav[-1])
            return
        if dx:
            idx = nav.index(selected) + dx
            self._select(nav[max(0, min(idx, len(nav) - 1))])
            return
        # the recent row is one short-ish row, so up/down hop by column
        if selected in recent:
            col = recent.index(selected)
            if dy > 0 and visible:
                self._select(visible[min(col, len(visible) - 1)])
            return
        idx = visible.index(selected)
        if dy < 0 and idx < self.COLUMNS and recent:
            self._select(recent[min(idx, len(recent) - 1)])
            return
        idx += dy * self.COLUMNS
        self._select(visible[max(0, min(idx, len(visible) - 1))])

    def _activate_selected(self):
        if panel := self.theme_switcher.open_panel:
            panel.activate_cursor()
            return
        if selected := self._selected_child():
            self.on_wallpaper_selected(selected.get_parent(), selected)

    @staticmethod
    def _full_path(file_name: str) -> str:
        return os.path.normpath(os.path.join(config.WALLPAPERS_DIR, file_name))

    def _is_current(self, full_path: str) -> bool:
        # full path, so a same-named file in another folder isn't marked
        current = self._current_path or self.wallpaper_service.get_wallpaper_path()
        return bool(current) and os.path.normpath(current) == os.path.normpath(
            full_path
        )

    def on_wallpaper_selected(self, flowbox, child):
        full_path = child.full_path
        scheme = self.theme_switcher.scheme
        if not os.path.isfile(full_path):
            logger.warning(f"Wallpaper is gone: {full_path}")
            return
        self._unselect_all(keep=flowbox)
        self._add_to_recent(full_path)

        self.wallpaper_service.apply_wallpaper(full_path)
        # preview before the lockscreen: it's what the user sees (player bg)
        self.wallpaper_service.queue_pick(
            partial(save_wallpaper_history, full_path),
            partial(save_recent_wallpapers, list(self._recent)),
            partial(self.theme_service.generate_theme, full_path, scheme),
            partial(self._make_preview, full_path),
            partial(generate_lockscreen_image, full_path),
        )

        self._current_path = full_path
        self.update_badge_visibility()
        self.focus_search()

    def _add_to_recent(self, full_path: str):
        rest = [p for p in self._recent if p != full_path]
        self._recent = [full_path, *rest][: self.COLUMNS]
        self._rebuild_recent()

    def _make_preview(self, full_path: str):
        preview_path = generate_wallpaper_preview(full_path)
        if preview_path:
            self.wallpaper_service.set_wallpaper_path(full_path, preview_path)

    def update_badge_visibility(self):
        def _sync():
            children = [*self._children.values(), *self.recent_box.get_children()]
            for child in children:
                child.badge.set_visible(self._is_current(child.full_path))
            return False

        GLib.idle_add(_sync)

    def on_search_entry_key_press(self, widget, event):
        mods = int(event.state & self._CORE_MODS)
        handler = self._keymap.get((event.keyval, mods))
        if handler is None:
            return False
        handler()
        return True

    @staticmethod
    def _is_image(file_name: str) -> bool:
        return file_name.lower().endswith(IMAGE_EXTENSIONS)

    def destroy(self):
        self._scan_generation += 1  # invalidate queued idle callbacks
        self.executor.shutdown(wait=False, cancel_futures=True)
        if self.file_monitor:
            self.file_monitor.cancel()
        super().destroy()
