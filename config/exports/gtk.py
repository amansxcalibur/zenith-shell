from pathlib import Path

from config.info import EXPORTS_DIR
from config.exports.palette import (
    TEMPLATE_DIR,
    VAR_REFERENCE,
    get_rgba,
    get_palette,
    format_rgba,
    write_if_changed,
)

GTK_DIR = EXPORTS_DIR / "gtk"

# same as the shell's --glass-window
GLASS_ALPHA = 0.8
# --glass-pane
GLASS_PANE_ALPHA = 0.3
# 1px was too small, GTK asked for no blur
BACKDROP_BLUR = "window { backdrop-filter: blur(10px); }"

# libadwaita variable -> our palette key
LIBADWAITA_COLORS = {
    "accent-bg-color": "primary",
    "accent-fg-color": "on-primary",
    "destructive-bg-color": "error",
    "destructive-fg-color": "on-error",
    "window-bg-color": "surface",
    "window-fg-color": "on-surface",
    "view-bg-color": "surface",
    "view-fg-color": "on-surface",
    "headerbar-bg-color": "surface-container",
    "headerbar-fg-color": "on-surface",
    "headerbar-backdrop-color": "surface",
    "sidebar-bg-color": "surface-container-low",
    "sidebar-fg-color": "on-surface",
    "sidebar-backdrop-color": "surface-container-low",
    "secondary-sidebar-bg-color": "surface-container-low",
    "secondary-sidebar-fg-color": "on-surface",
    "card-bg-color": "surface-container",
    "card-fg-color": "on-surface",
    "thumbnail-bg-color": "surface-container-high",
    "thumbnail-fg-color": "on-surface",
    "dialog-bg-color": "surface-container-high",
    "dialog-fg-color": "on-surface",
    "popover-bg-color": "surface-container-high",
    "popover-fg-color": "on-surface",
}


def get_export_path(version: int) -> Path:
    return GTK_DIR / f"gtk{version}.css"


def get_glass_colors(palette: dict[str, str]) -> dict[str, str]:
    tint = get_rgba(palette.get("glass-tint", ""))
    shine = get_rgba(palette.get("glass-shine", ""))
    if tint is None or shine is None:
        return {}
    pane_alpha = shine[3] * GLASS_PANE_ALPHA
    # libadwaita draws the sidebar next to the view, not over it, so the pane is pre-mixed
    sidebar_rgb = [
        t * (1 - pane_alpha) + s * pane_alpha for t, s in zip(tint[:3], shine[:3])
    ]
    window = format_rgba(*tint[:3], GLASS_ALPHA)
    pane = format_rgba(*shine[:3], pane_alpha)
    sidebar = format_rgba(*sidebar_rgb, GLASS_ALPHA)
    return {
        "window-bg-color": window,
        "view-bg-color": window,
        "headerbar-bg-color": "transparent",
        "headerbar-backdrop-color": "transparent",
        "sidebar-bg-color": sidebar,
        "sidebar-backdrop-color": sidebar,
        "secondary-sidebar-bg-color": sidebar,
        "card-bg-color": pane,
        "thumbnail-bg-color": pane,
    }


def get_libadwaita_block(palette: dict[str, str], indent: str, is_glass: bool) -> str:
    colors = {
        name: palette[key] for name, key in LIBADWAITA_COLORS.items() if key in palette
    }
    if is_glass:
        colors.update(get_glass_colors(palette))
    return "\n".join(f"{indent}--{name}: {value};" for name, value in colors.items())


def render_gtk4(
    dark: dict[str, str], light: dict[str, str], is_glass: bool = False
) -> str:
    # media queries follow color-scheme live, unlike the rest of this file
    text = (
        f":root {{\n{get_libadwaita_block(light, '  ', is_glass)}\n}}\n\n"
        "@media (prefers-color-scheme: dark) {\n"
        f"  :root {{\n{get_libadwaita_block(dark, '    ', is_glass)}\n  }}\n}}\n"
    )
    # gtk 4.24 only gets compositor blur where it asks for it
    return f"{text}\n{BACKDROP_BLUR}\n" if is_glass else text


def get_glass_over_tint(palette: dict[str, str], key: str, alpha: float) -> str:
    tint, top = get_rgba(palette.get("glass-tint", "")), get_rgba(palette.get(key, ""))
    if tint is None or top is None:
        return ""
    a = top[3] * alpha
    return format_rgba(*(t * (1 - a) + c * a for t, c in zip(tint[:3], top[:3])), 1)


# no blur here, it'd make every GTK3 dialog see-through, so glass is pre-mixed over the tint
def get_gtk3_glass_colors(palette: dict[str, str]) -> dict[str, str]:
    colors = {
        "surface": palette.get("glass-tint", ""),
        "well": get_glass_over_tint(palette, "glass-well", 1),
        "pane": get_glass_over_tint(palette, "glass-shine", GLASS_PANE_ALPHA),
    }
    return colors if all(colors.values()) else {}


def render_gtk3_file_chooser(
    palette: dict[str, str], is_dark: bool, is_glass: bool = False
) -> str:
    # same picks as the shell's .settings-btn
    bright, on_bright = (
        ("surface-bright", "on-surface") if is_dark else ("primary", "on-primary")
    )
    # light mirrors the settings window
    frame, well = (
        ("surface", "shadow")
        if is_dark
        else ("surface-container-high", "true-surface-bright")
    )
    palette = {
        **palette,
        "surface": palette.get(frame, ""),
        "well": palette.get(well, ""),
        "button": palette.get("surface-semi-bright", ""),
        "button-bright": palette.get(bright, ""),
        "on-button-bright": palette.get(on_bright, ""),
        "pane": palette.get(frame, ""),
        "caret": palette.get("cursor") or palette.get("on-surface", ""),
    }
    if is_glass:
        palette.update(get_gtk3_glass_colors(palette))
    template = (TEMPLATE_DIR / "gtk3.css").read_text()
    missing = [m for m in VAR_REFERENCE.findall(template) if not palette.get(m)]
    if missing:
        return ""
    return VAR_REFERENCE.sub(lambda m: palette[m.group(1)], template)


# true when the GTK3 file changed
def write_gtk_themes(
    dark_css: str,
    light_css: str,
    is_dark: bool,
    is_glass: bool = False,
    can_blur: bool = False,
) -> bool:
    dark, light = get_palette(dark_css), get_palette(light_css)
    write_if_changed(get_export_path(4), render_gtk4(dark, light, can_blur))
    return write_if_changed(
        get_export_path(3),
        render_gtk3_file_chooser(dark if is_dark else light, is_dark, is_glass),
    )
