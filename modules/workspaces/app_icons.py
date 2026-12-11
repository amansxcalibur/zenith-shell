import os
from functools import lru_cache

import cairo

from utils.ui_scale import scaled
from utils.icon_resolver import IconResolver

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GdkPixbuf, Gdk  # type: ignore

_resolver: IconResolver | None = None


def get_app_icon_surface(app_id: str | None) -> cairo.Surface | None:
    if not app_id:
        return None
    return _load_surface(app_id)


@lru_cache(maxsize=64)
def _load_surface(app_id: str) -> cairo.Surface | None:
    pixbuf = _load_pixbuf(app_id, scaled(32))
    if pixbuf is None:
        return None
    return Gdk.cairo_surface_create_from_pixbuf(pixbuf, 1, None)


def _load_pixbuf(app_id: str, size: int) -> GdkPixbuf.Pixbuf | None:
    icon = _get_resolver().get_icon(app_id)
    if not icon:
        return None

    try:
        if os.path.isabs(icon):
            return GdkPixbuf.Pixbuf.new_from_file_at_size(icon, size, size)
        return Gtk.IconTheme.get_default().load_icon(
            icon, size, Gtk.IconLookupFlags.FORCE_SIZE
        )
    except Exception:
        return None


def _get_resolver() -> IconResolver:
    global _resolver
    if _resolver is None:
        _resolver = IconResolver()
        _resolver.add_change_callback(_load_surface.cache_clear)
        Gtk.IconTheme.get_default().connect(
            "changed", lambda *_: _load_surface.cache_clear()
        )
    return _resolver
