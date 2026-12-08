import os
import sys
import shlex
import hashlib
import subprocess
from pathlib import Path
from loguru import logger
from collections.abc import Callable

from fabric.utils.helpers import bulk_replace
from config.info import ROOT_DIR, IS_WAYLAND, SHELL_NAME

from gi.repository import Gdk, Gio, GLib  # type: ignore


_closed_windows: set = set()
_remap_source: int = 0
_remap_display_hooked = False


def _remap_closed_windows():
    global _remap_source
    _remap_source = 0
    display = Gdk.Display.get_default()
    if display is None or display.get_n_monitors() == 0:
        return False  # "monitor-added" brings us back
    from gi.repository import GtkLayerShell  # type: ignore

    monitor = display.get_monitor(0)
    logger.info(
        f"A monitor went away; showing {len(_closed_windows)} shell windows again on the remaining one"
    )
    while _closed_windows:
        window = _closed_windows.pop()
        GtkLayerShell.set_monitor(window, monitor)
        window.hide()
        window.show()
    return False


def _schedule_remap(*_):
    global _remap_source
    if _closed_windows and not _remap_source:
        # let GDK drop the removed monitor before we map again
        _remap_source = GLib.timeout_add(500, _remap_closed_windows)


def keep_window(window) -> bool:
    # when all monitors are unplugged, windows are destroyed cuz no layer. So we
    # don't let gtk destroy the window and map it back again when a monitor arrives
    global _remap_display_hooked
    if IS_WAYLAND and window.get_visible():
        if not _remap_display_hooked:
            Gdk.Display.get_default().connect("monitor-added", _schedule_remap)
            _remap_display_hooked = True
        _closed_windows.add(window)
        _schedule_remap()
    return True


def raise_layer_windows(windows) -> None:
    # a layer switch lands on top; one window at a time, each switch needs its own commit
    from gi.repository import GtkLayerShell  # type: ignore

    pending = [w for w in windows if w is not None and w.get_mapped()]
    if not pending:
        return
    window, rest = pending[0], pending[1:]
    layer = GtkLayerShell.get_layer(window)

    def restore():
        GtkLayerShell.set_layer(window, layer)
        run_after_next_frame(window, lambda: raise_layer_windows(rest))

    GtkLayerShell.set_layer(window, GtkLayerShell.Layer.OVERLAY)
    run_after_next_frame(window, restore)


def run_after_next_frame(widget, callback: Callable[[], None]) -> None:
    clock = widget.get_frame_clock()
    if clock is None:
        return

    def on_paint(*_):
        clock.disconnect(handler_id)
        callback()

    handler_id = clock.connect("after-paint", on_paint)
    widget.queue_draw()


def toggle_class(widget, remove, add):
    widget.remove_style_class(remove)
    widget.add_style_class(add)


def set_style_class(widget, name: str, is_set: bool):
    context = widget.get_style_context()
    if is_set:
        context.add_class(name)
    else:
        context.remove_class(name)


_settings_process: subprocess.Popen | None = None


def open_settings():
    global _settings_process

    if _settings_process is not None and _settings_process.poll() is None:
        return

    logger.debug(f"Opening settings module from root: {ROOT_DIR}")

    # shell_command = f"cd {ROOT_DIR} && {sys.executable} -m settings"

    # _settings_process, _ = exec_shell_command_async_with_cwd(
    #     cmd=["sh", "-c", shell_command], cwd=ROOT_DIR
    # )

    _settings_process = subprocess.Popen(
        [sys.executable, "-m", "settings"], cwd=ROOT_DIR
    )


def sync_settings_theme(is_light: bool) -> None:
    # No _settings_process check: settings may have outlived a shell restart.
    # If it isn't running, fabric-cli just fails to find the instance.
    from fabric.utils.helpers import exec_shell_command_async

    exec_shell_command_async(
        f"fabric-cli exec {SHELL_NAME}-settings "
        f"'settings_window.set_light_theme({is_light})'"
    )


def exec_shell_command_async_with_cwd(
    cmd: str | list[str],
    callback: Callable | None = None,
    cwd: str | None = None,
) -> tuple[Gio.Subprocess | None, Gio.DataInputStream]:
    launcher = Gio.SubprocessLauncher.new(
        Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE
    )

    if cwd:
        launcher.set_cwd(os.fspath(cwd))

    process = launcher.spawnv(shlex.split(cmd) if isinstance(cmd, str) else cmd)

    stdout = Gio.DataInputStream(
        base_stream=process.get_stdout_pipe(),
        close_base_stream=True,
    )

    def reader_loop(stream: Gio.DataInputStream):
        def read_line(stream: Gio.DataInputStream, res: Gio.AsyncResult):
            try:
                output, *_ = stream.read_line_finish_utf8(res)
                if output is not None:
                    if callback:
                        callback(output)
                    reader_loop(stream)
            except Exception as e:
                logger.error(f"Error reading stream: {e}")

        stream.read_line_async(GLib.PRIORITY_DEFAULT, None, read_line)

    reader_loop(stdout)
    return process, stdout


def restart_shell():
    subprocess.Popen([sys.executable] + sys.argv)
    os._exit(0)


def hash_file(file_path: Path) -> str:
    mtime = file_path.stat().st_mtime
    identity_string = f"{file_path.absolute()}_{mtime}"
    file_hash = hashlib.md5(identity_string.encode("utf-8")).hexdigest()

    return file_hash


def get_screen_resolution_gdk() -> tuple[int, int]:
    from gi.repository import Gdk  # type: ignore

    display = Gdk.Display.get_default()
    if display is None:  # fabric makes it falsy
        raise RuntimeError("No Gdk display")

    # wayland has no primary monitor
    monitor = display.get_primary_monitor() or display.get_monitor(0)
    if not monitor:
        raise RuntimeError("No monitor")

    geometry = monitor.get_geometry()
    return geometry.width, geometry.height


def format_accel_to_keybind(accel_name: str) -> str:
    return bulk_replace(
        accel_name,
        ["<Mod2>", "<Shift>", "<Primary>", "<Mod4><Super>", "<Alt>"],
        [" ", "Shift ", "Ctrl ", "Super ", "Alt "],
    )


def bind_group_toggle(switch, targets):
    def apply(active):
        for w in targets:
            set_enabled(w, active)

    apply(switch.get_active())
    switch.connect("notify::active", lambda s, _p: apply(s.get_active()))


def set_enabled(widget, is_enabled: bool):
    widget.set_sensitive(is_enabled)
    widget.set_opacity(1.0 if is_enabled else 0.4)


def get_absolute_wayland_widget_position(widget):
    """Compute widget's current absolute (x, y) screen position."""
    if not IS_WAYLAND:
        return False, 0, 0

    from gi.repository import GtkLayerShell  # type: ignore

    toplevel = widget.get_toplevel()
    win = toplevel.get_window()
    display = Gdk.Display.get_default()
    monitor = display.get_monitor_at_window(win) or display.get_monitor(0)
    geo = monitor.get_geometry()

    # window (toplevel) position via anchors/margins, as before
    win_alloc = toplevel.get_allocation()
    win_w, win_h = win_alloc.width, win_alloc.height

    anchored_top = GtkLayerShell.get_anchor(toplevel, GtkLayerShell.Edge.TOP)
    anchored_bottom = GtkLayerShell.get_anchor(toplevel, GtkLayerShell.Edge.BOTTOM)
    anchored_left = GtkLayerShell.get_anchor(toplevel, GtkLayerShell.Edge.LEFT)
    anchored_right = GtkLayerShell.get_anchor(toplevel, GtkLayerShell.Edge.RIGHT)

    margin_top = GtkLayerShell.get_margin(toplevel, GtkLayerShell.Edge.TOP)
    margin_bottom = GtkLayerShell.get_margin(toplevel, GtkLayerShell.Edge.BOTTOM)
    margin_left = GtkLayerShell.get_margin(toplevel, GtkLayerShell.Edge.LEFT)
    margin_right = GtkLayerShell.get_margin(toplevel, GtkLayerShell.Edge.RIGHT)

    if anchored_left and not anchored_right:
        win_x = geo.x + margin_left
    elif anchored_right and not anchored_left:
        win_x = geo.x + geo.width - margin_right - win_w
    elif anchored_left and anchored_right:
        win_x = geo.x + margin_left
    else:
        win_x = geo.x + (geo.width - win_w) // 2

    if anchored_top and not anchored_bottom:
        win_y = geo.y + margin_top
    elif anchored_bottom and not anchored_top:
        win_y = geo.y + geo.height - margin_bottom - win_h
    elif anchored_top and anchored_bottom:
        win_y = geo.y + margin_top
    else:
        win_y = geo.y + (geo.height - win_h) // 2

    return True, win_x, win_y


def get_display_path(path: str) -> str:
    home = os.path.expanduser("~")
    if path.startswith(home + os.sep):
        return "~" + path[len(home) :]
    return path
