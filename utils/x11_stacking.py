from Xlib import X, error
from loguru import logger


def stack_below(window, sibling) -> None:
    if window._xwindow is None:  # not drawn even once
        return

    display = window._xdisplay
    try:
        frame = _find_wm_frame(display, sibling.get_window().get_xid())
        window._xwindow.configure(sibling=frame, stack_mode=X.Below)
        display.sync()
    except error.XError as e:
        logger.warning(f"Could not stack {window.get_title()}: {e}")


def _find_wm_frame(display, xid: int):
    window = display.create_resource_object("window", xid)
    while True:
        tree = window.query_tree()
        if tree.parent == tree.root:
            return window
        window = tree.parent
