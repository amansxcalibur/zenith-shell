from collections.abc import Iterable

from widgets.animated_scale import AnimatedScale
from widgets.gapped_slider import add_slider_stops, cut_slider_gap


class MaterialSlider(AnimatedScale):
    def __init__(
        self,
        min_value: float,
        max_value: float,
        value: float,
        stops: Iterable[float] | None = None,
        default: float | None = None,
        **kwargs,
    ):
        super().__init__(
            name="material-slider",
            orientation="h",
            h_expand=True,
            increments=(1, 1),
            min_value=min_value,
            max_value=max_value,
            value=value,
            **kwargs,
        )
        self.set_round_digits(0)
        cut_slider_gap(self)
        # a continuous slider only marks its end
        add_slider_stops(self, (max_value,) if stops is None else stops, default)
