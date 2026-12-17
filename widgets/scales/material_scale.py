from enum import Enum
from typing import Literal
from collections.abc import Callable, Iterable

from icons.icon import Icon

from utils.ui_scale import scaled

from widgets.scales.animated_scale import AnimatedScale
from widgets.scales.gapped_scale import HANDLE_GAP, cut_scale_gap
from widgets.scales.track_decor import TrackDecor, add_scale_stops


class ScaleSize(Enum):
    SMALL = "small"
    MEDIUM = "medium"
    LARGE = "large"


CORNER_RADII = {  # as in the stylesheets
    ScaleSize.SMALL: scaled(4),
    ScaleSize.MEDIUM: scaled(8),
    ScaleSize.LARGE: scaled(10),
}


class MaterialScale(AnimatedScale):
    def __init__(
        self,
        min_value: float,
        max_value: float,
        value: float,
        size: ScaleSize = ScaleSize.MEDIUM,
        orientation: Literal["h", "v"] = "h",
        stops: Iterable[float] | None = None,
        default: float | None = None,
        icon: Icon | None = None,
        icon_position: Literal["start", "end"] = "end",
        is_icon_solid: bool = True,
        value_text: Callable[[], str] | None = None,
        style_classes: Iterable[str] = (),
        **kwargs,
    ):
        if size == ScaleSize.MEDIUM:
            kwargs.setdefault("increments", (1, 1))
        kwargs.setdefault("h_expand", True)
        super().__init__(
            name="material-scale",
            style_classes=[size.value, *style_classes],
            orientation=orientation,
            inverted=orientation == "v",  # fills from the bottom
            min_value=min_value,
            max_value=max_value,
            value=value,
            **kwargs,
        )
        if size == ScaleSize.MEDIUM:
            self.set_round_digits(0)
        gap = scaled(3) if size == ScaleSize.SMALL else HANDLE_GAP
        cut_scale_gap(self, gap)
        if stops is None:
            stops = () if size == ScaleSize.LARGE else (max_value,)
        add_scale_stops(self, stops, default, inset=CORNER_RADII[size], gap=gap)
        # after the stops so the icon is on top
        self._decor = (
            TrackDecor(self, icon, value_text, icon_position, is_icon_solid)
            if icon
            else None
        )

    def set_icon(self, icon: Icon):
        if self._decor:
            self._decor.icon = icon
            self.queue_draw()
