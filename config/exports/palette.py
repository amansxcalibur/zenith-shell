import os
import re
import colorsys
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"

CSS_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
CSS_VARIABLE = re.compile(r"--([\w-]+)\s*:\s*([^;]+);")
VAR_REFERENCE = re.compile(r"var\(\s*--([\w-]+)\s*\)")
COLOR_FUNCTION = re.compile(r"^([a-z]+)\((.*)\)$", re.DOTALL)


def get_palette(css: str) -> dict[str, str]:
    palette = {
        name: value.strip()
        for name, value in CSS_VARIABLE.findall(CSS_COMMENT.sub("", css))
    }

    def resolve(value: str, depth: int = 0) -> str:
        if depth > 8:
            return value
        return VAR_REFERENCE.sub(
            lambda m: resolve(palette.get(m.group(1), m.group(0)), depth + 1), value
        )

    return {name: resolve(value) for name, value in palette.items()}


def split_arguments(text: str) -> list[str]:
    arguments, depth, start = [], 0, 0
    for i, char in enumerate(text):
        depth += {"(": 1, ")": -1}.get(char, 0)
        if char == "," and depth == 0:
            arguments.append(text[start:i])
            start = i + 1
    return [*arguments, text[start:]]


# same math as GTK's shade(): scales lightness and saturation in HLS
def shade(rgba: tuple[float, ...], factor: float) -> tuple[float, ...]:
    h, l, s = colorsys.rgb_to_hls(*(c / 255 for c in rgba[:3]))
    l, s = min(max(l * factor, 0), 1), min(max(s * factor, 0), 1)
    return (*(c * 255 for c in colorsys.hls_to_rgb(h, l, s)), rgba[3])


def get_function_rgba(
    name: str, arguments: list[str]
) -> tuple[float, float, float, float] | None:
    *color_arguments, factor_argument = arguments
    colors = [get_rgba(color) for color in color_arguments]
    if None in colors:
        return None
    factor = float(factor_argument)
    if name == "alpha" and len(colors) == 1:
        return (*colors[0][:3], colors[0][3] * factor)
    if name == "shade" and len(colors) == 1:
        return shade(colors[0], factor)
    if name == "mix" and len(colors) == 2:
        return tuple(a + (b - a) * factor for a, b in zip(*colors))
    return None


def get_rgba(value: str) -> tuple[float, float, float, float] | None:
    value = value.strip()
    if match := COLOR_FUNCTION.match(value):
        try:
            return get_function_rgba(match.group(1), split_arguments(match.group(2)))
        except ValueError:
            return None
    hex_digits = value.removeprefix("#")
    if not value.startswith("#") or len(hex_digits) not in (6, 8):
        return None
    try:
        channels = [int(hex_digits[i : i + 2], 16) for i in range(0, len(hex_digits), 2)]
    except ValueError:
        return None
    return (*channels[:3], channels[3] / 255 if len(channels) == 4 else 1.0)


def format_rgba(r: float, g: float, b: float, a: float) -> str:
    return f"rgba({round(r)}, {round(g)}, {round(b)}, {round(a, 3)})"


def write_if_changed(path: Path, text: str) -> bool:
    try:
        if path.read_text() == text:
            return False
    except OSError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(".tmp")
    temp_path.write_text(text)
    os.replace(temp_path, path)
    return True
