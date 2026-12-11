from collections.abc import Callable, Sequence

from fabric.widgets.box import Box
from fabric.widgets.label import Label

from utils.ui_scale import scaled

from widgets.scales.material_scale import MaterialScale


class StepScale(Box):
    def __init__(
        self,
        title: str,
        steps: Sequence[float],
        value: float,
        on_picked: Callable[[float], None],
        default: float | None = None,
        format_value: Callable[[float], str] = str,
    ):
        self._steps = steps
        self._value = value
        self._on_picked = on_picked
        self._format_value = format_value

        name_label = Label(label=title, h_align="start", h_expand=True)
        self._value_label = Label(
            label=format_value(value), style_classes="slider-value-label"
        )
        self._value_label.set_xalign(1)
        # over the steps' indexes, they may be unevenly spaced
        slider = MaterialScale(
            min_value=0,
            max_value=len(steps) - 1,
            value=steps.index(value),
            stops=range(len(steps)),
            default=None if default is None else steps.index(default),
        )
        slider.connect("value-changed", self._on_value_changed)

        super().__init__(
            orientation="v",
            spacing=scaled(4),
            h_expand=True,
            children=[Box(children=[name_label, self._value_label]), slider],
        )

    def _on_value_changed(self, slider: MaterialScale):
        value = self._steps[round(slider.get_value())]
        if value == self._value:
            return
        self._value = value
        self._value_label.set_label(self._format_value(value))
        self._on_picked(value)
