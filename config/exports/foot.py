from pathlib import Path

from config.info import EXPORTS_DIR
from config.exports.palette import (
    TEMPLATE_DIR,
    VAR_REFERENCE,
    get_rgba,
    get_palette,
    write_if_changed,
)

FOOT_DIR = EXPORTS_DIR / "foot"


def get_export_path() -> Path:
    return FOOT_DIR / "foot.ini"


# foot wants rrggbb, no # and no alpha
def get_foot_color(value: str) -> str | None:
    rgba = get_rgba(value)
    return rgba and "".join(f"{round(c):02x}" for c in rgba[:3])


# None when the theme misses a color, so foot keeps its default for that slot
def fill_line(line: str, palette: dict[str, str]) -> str | None:
    colors = {
        name: get_foot_color(palette.get(name, ""))
        for name in VAR_REFERENCE.findall(line)
    }
    if not all(colors.values()):
        return None
    return VAR_REFERENCE.sub(lambda m: colors[m.group(1)], line)


def render_colors(palette: dict[str, str]) -> str:
    template = (TEMPLATE_DIR / "foot.ini").read_text().splitlines()
    lines = [fill_line(line, palette) for line in template]
    return "\n".join(line for line in lines if line is not None) + "\n"


# foot 1.26+ switches between these with initial-color-theme or SIGUSR1/2
def render_foot(dark: dict[str, str], light: dict[str, str], is_dark: bool) -> str:
    return (
        f"initial-color-theme={'dark' if is_dark else 'light'}\n\n"
        f"[colors-dark]\n{render_colors(dark)}\n"
        f"[colors-light]\n{render_colors(light)}"
    )


def write_foot_theme(dark_css: str, light_css: str, is_dark: bool) -> bool:
    text = render_foot(get_palette(dark_css), get_palette(light_css), is_dark)
    return write_if_changed(get_export_path(), text)
