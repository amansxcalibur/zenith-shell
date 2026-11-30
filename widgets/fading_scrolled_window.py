import cairo

from fabric.widgets.scrolledwindow import ScrolledWindow

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # type: ignore


class FadingScrolledWindow(ScrolledWindow):
    # fades the content itself rather than painting a color over it, so it
    # works on glass where there's no solid background to fade into
    def __init__(self, fade: int = 32, **kwargs):
        super().__init__(**kwargs)
        self.fade = fade
        adjustment = self.get_vadjustment()
        adjustment.connect("value-changed", lambda *_: self.queue_draw())
        adjustment.connect("changed", lambda *_: self.queue_draw())

    def do_draw(self, cr) -> bool:
        adjustment = self.get_vadjustment()
        value = adjustment.get_value()
        hidden_below = adjustment.get_upper() - adjustment.get_page_size() - value
        if value <= 0 and hidden_below <= 0:
            return Gtk.ScrolledWindow.do_draw(self, cr)

        height = self.get_allocated_height()
        cr.push_group()
        Gtk.ScrolledWindow.do_draw(self, cr)
        cr.pop_group_to_source()

        mask = cairo.LinearGradient(0, 0, 0, height)
        top = min(value, self.fade) / height
        bottom = min(hidden_below, self.fade) / height
        mask.add_color_stop_rgba(0, 0, 0, 0, 0 if top else 1)
        mask.add_color_stop_rgba(top, 0, 0, 0, 1)
        mask.add_color_stop_rgba(1 - bottom, 0, 0, 0, 1)
        mask.add_color_stop_rgba(1, 0, 0, 0, 0 if bottom else 1)
        cr.mask(mask)
        return False
