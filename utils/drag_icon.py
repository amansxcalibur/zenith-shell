import cairo

from wm.detect import detect_session

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk  # type: ignore

IS_HYPRLAND = detect_session() == "hyprland"


def set_drag_icon(
    context: Gdk.DragContext, surface: cairo.ImageSurface, x: float, y: float
):
    if not IS_HYPRLAND:
        surface.set_device_offset(-x, -y)
        Gtk.drag_set_icon_surface(context, surface)
        return
    icon = Gtk.DrawingArea()
    icon.set_size_request(surface.get_width(), surface.get_height())
    icon.connect("draw", _draw_held, context, surface, int(x), int(y))
    icon.show()
    Gtk.drag_set_icon_widget(context, icon, int(x), int(y))


def _draw_held(_widget, cr, context, surface, x: int, y: int) -> bool:
    cr.set_source_surface(surface, 0, 0)
    cr.paint()
    # hyprland forgets the icon offset on the next commit, so send it every frame
    context.set_hotspot(0, 0)
    context.set_hotspot(x, y)
    return True
