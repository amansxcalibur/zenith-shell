from fabric.widgets.box import Box


# icon font lines are taller than the icon, so let the row set the height.
# beats negative margins, those need retuning for every scale
class IconSlot(Box):
    def do_get_preferred_height(self) -> tuple[int, int]:
        return 0, 0

    def do_get_preferred_height_for_width(self, _width: int) -> tuple[int, int]:
        return 0, 0
