from fabric.widgets.label import Label


# please don't flame me for this
class EllipsizingLabel(Label):
    # fills its row, so the parent box needs h_expand or this shrinks to nothing
    def __init__(self, label: str = "", **kwargs):
        super().__init__(
            label=label,
            h_align="fill",
            h_expand=True,
            ellipsization="end",
            max_chars_width=1,
            **kwargs,
        )
        self.set_xalign(0)
