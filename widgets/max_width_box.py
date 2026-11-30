from fabric.widgets.box import Box

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # type: ignore


class MaxWidthBox(Box):
    def __init__(self, max_width: int, **kwargs):
        super().__init__(**kwargs)
        self.max_width = max_width

    def do_get_preferred_width(self):
        minimum, natural = Gtk.Box.do_get_preferred_width(self)
        return minimum, max(minimum, min(natural, self.max_width))
