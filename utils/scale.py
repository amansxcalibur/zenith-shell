import os
import re
import json
import math
from collections.abc import Callable

from fabric import Application
from fabric.utils.helpers import compile_css

from config.info import CONFIG_FILE

MIN_SCALE, MAX_SCALE = 0.5, 2.0

# a number right before "px", not inside a name like #icon-24px
_PX_PATTERN = re.compile(r"(?<![\w.-])(-?\d*\.?\d+)px\b")


def read_ui_scale() -> float:
    # read the file directly: the lock screen can't load the config manager
    try:
        with open(CONFIG_FILE) as f:
            scale = float(json.load(f)["ui"]["scale"])
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        return 1.0
    if math.isnan(scale):  # json allows it, round() doesn't
        return 1.0
    return min(max(scale, MIN_SCALE), MAX_SCALE)


UI_SCALE = read_ui_scale()


def set_scaled_stylesheet(
    app: Application,
    file_path: str,
    exposed_functions: dict[str, Callable] | None = None,
):
    with open(file_path) as f:
        css = compile_css(f.read(), os.path.dirname(file_path), exposed_functions)
    app.set_stylesheet_from_string(scale_css(css), compile=False)


def scale_css(css: str) -> str:
    if UI_SCALE == 1.0:
        return css
    return _PX_PATTERN.sub(_scale_px_match, css)


def _scale_px_match(match: re.Match) -> str:
    value = float(match.group(1))
    return f"{scaled(value)}px" if abs(value) > 1 else match.group(0)


def scaled(size: float) -> float:
    # 0, hairlines and -1 ("unset" in GTK) stay as they are
    if UI_SCALE == 1.0 or abs(size) <= 1:
        return size
    return round(size * UI_SCALE)


def scaled_font(size: float | None) -> float | None:
    return None if size is None else size * UI_SCALE
