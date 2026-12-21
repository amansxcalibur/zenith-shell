import functools
import importlib
from typing import TYPE_CHECKING

from .detect import BACKENDS, bootstrap_wm, detect_session

# the installer imports this before the venv exists, stdlib only
if TYPE_CHECKING:
    from .base import WindowManager


@functools.cache
def get_wm() -> "WindowManager":
    name = bootstrap_wm() or detect_session()
    if name not in BACKENDS:
        from .unknown import UnknownWM

        return UnknownWM()
    module, cls = BACKENDS[name][1].split(":")
    return getattr(importlib.import_module(module), cls)()


@functools.cache
def glass_mode() -> bool:
    from config.config import config
    from config.info import IS_WAYLAND

    return bool(config.get("theme.glass")) and IS_WAYLAND and get_wm().can_blur


def can_blur_gtk_apps() -> bool:
    return glass_mode() and get_wm().can_blur_on_request


def wm_corner_radius() -> int | None:
    return get_wm().get_corner_radius()
