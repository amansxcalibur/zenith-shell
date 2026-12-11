import re
from functools import lru_cache

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Rsvg", "2.0")
from gi.repository import Gtk, Gdk, Rsvg  # type: ignore

from config.info import ROOT_DIR

from utils.ui_scale import scaled

LOGO_PATH = ROOT_DIR / "svg" / "zenith-logo.svg"
TRANSPARENT = "rgba(0,0,0,0)"


def _css_color(rgba: Gdk.RGBA) -> str:
    r, g, b = (round(channel * 255) for channel in (rgba.red, rgba.green, rgba.blue))
    return f"rgba({r},{g},{b},{rgba.alpha:.3f})"


@lru_cache(maxsize=8)
def _themed_handle(background: str, foreground: str) -> Rsvg.Handle:
    style = (
        f"<style>.zenith-bg{{fill:{background}}}.zenith-fg{{fill:{foreground}}}"
        f".zenith-stroke{{stroke:{foreground}}}</style>"
    )
    svg = re.sub(
        r"<style>.*?</style>", style, LOGO_PATH.read_text(), count=1, flags=re.DOTALL
    )
    return Rsvg.Handle.new_from_data(svg.encode())


class ZenithLogo(Gtk.DrawingArea):
    def __init__(self, size: int = scaled(128), **kwargs):
        super().__init__(name="zenith-logo", **kwargs)
        self.set_size_request(size, size)
        self.connect("style-updated", lambda *_: self.queue_draw())

    def do_draw(self, cr: cairo.Context):
        context = self.get_style_context()
        state = context.get_state()
        background = _css_color(context.get_property("background-color", state))
        foreground = context.get_color(state)

        # the largest centred square
        width, height = self.get_allocated_width(), self.get_allocated_height()
        side = min(width, height)
        viewport = Rsvg.Rectangle()
        viewport.x, viewport.y = (width - side) / 2, (height - side) / 2
        viewport.width = viewport.height = side

        if foreground.alpha >= 1:
            _themed_handle(background, _css_color(foreground)).render_document(
                cr, viewport
            )
            return False

        # translucent letters show what's behind the logo, not the badge: the
        # badge is drawn alone, the letters are cut out of it, then drawn in
        # their colour (fully transparent in glass mode, where they show the
        # blurred window)
        cr.push_group()
        _themed_handle(background, TRANSPARENT).render_document(cr, viewport)
        cr.push_group()
        _themed_handle(TRANSPARENT, "rgb(0,0,0)").render_document(cr, viewport)
        letters = cr.pop_group()
        cr.set_operator(cairo.OPERATOR_DEST_OUT)
        cr.set_source(letters)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        _themed_handle(TRANSPARENT, _css_color(foreground)).render_document(
            cr, viewport
        )
        cr.pop_group_to_source()
        cr.paint()
        return False
