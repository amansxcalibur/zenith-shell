from collections.abc import Iterable

from fabric.widgets.stack import Stack
from fabric.widgets.widget import Widget

from .scale_box import AnimatedScaleBox

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib  # type: ignore


class ElasticStack(AnimatedScaleBox):
    def __init__(
        self,
        bounce_duration: float = 0.35,
        bounce_bezier: tuple[float, float, float, float] = (0.34, 1.56, 0.64, 1.0),
        bounce: bool = True,
        overshoot: float = 0.20,
        children: Widget | Iterable[Widget] | None = None,
        **stack_kwargs,
    ):
        self._inner_stack = Stack(**stack_kwargs)
        self._bounce_duration = bounce_duration
        self._bounce_bezier = bounce_bezier
        self._last_visible: Widget | None = None
        self._pending_overshoot: float | None = None
        self._bounce: bool = bounce
        self._overshoot = overshoot

        super().__init__(scale=1.0, child=self._inner_stack)

        if children is not None:
            if isinstance(children, Widget):
                children = [children]
            for child in children:
                self._inner_stack.add(child)

            self._last_visible = self._inner_stack.get_visible_child()
            self._park_inactive()

        self._inner_stack.connect(
            "notify::visible-child", self._on_visible_child_changed
        )
        self._inner_stack.connect(
            "notify::transition-running", self._on_transition_running_changed
        )

    def get_inner_stack(self) -> Stack:
        return self._inner_stack

    def get_bounce(self) -> bool:
        return self._bounce

    def set_bounce(self, value: bool) -> None:
        self._bounce = value

    def add_named(self, widget, name):
        self._inner_stack.add_named(widget, name)
        self._park_inactive()

    def set_visible_child(self, widget):
        widget.show()
        self._inner_stack.set_visible_child(widget)
        self._park_when_idle()

    def set_visible_child_name(self, name):
        widget = self._inner_stack.get_child_by_name(name)
        if widget is not None:
            widget.show()
        self._inner_stack.set_visible_child_name(name)
        self._park_when_idle()

    # GTK restyles child-invisible pages too, only hidden ones get skipped
    def _park_inactive(self):
        current = self._inner_stack.get_visible_child()
        for child in self._inner_stack.get_children():
            if child is current:
                continue
            if not child.get_no_show_all():
                child.show_all()
                child.set_no_show_all(True)
            child.hide()

    def _park_when_idle(self):
        if not self._inner_stack.get_transition_running():
            self._park_inactive()

    def get_visible_child(self):
        return self._inner_stack.get_visible_child()

    def get_visible_child_name(self):
        return self._inner_stack.get_visible_child_name()

    def _get_natural_area(self, widget):
        _, nat = widget.get_preferred_size()
        return nat.width * nat.height

    def _on_visible_child_changed(self, stack, _param):
        if not self._bounce:
            return

        incoming = stack.get_visible_child()
        if incoming is None:
            self._last_visible = None
            return

        if self._last_visible is not None and self._last_visible is not incoming:
            incoming_area = self._get_natural_area(incoming)
            last_area = self._get_natural_area(self._last_visible)

            differ = max(incoming_area, last_area) / max(
                min(last_area, incoming_area), 1e-5
            )  # small epsilon to prevent ZeroDivisionError

            scale_factor = min(1.0, (differ - 1.0) / (1.8 - 1.0)) ** 6
            if incoming_area >= last_area:
                overshoot = 1.0 + (self._overshoot * scale_factor)
            else:
                overshoot = 1.0 - (self._overshoot * scale_factor)

            duration_s = stack.get_transition_duration() / 1000.0

            # animate to overshoot over the same duration as the stack transition
            self.animate_to(overshoot, duration=duration_s, bezier=(0.4, 0.0, 1.0, 1.0))

            # after transition completes, spring back to 1.0
            # small size changes settle in half the time, big jumps take all of it
            GLib.timeout_add(
                stack.get_transition_duration(),
                self._spring_back,
                self._bounce_duration * (0.5 + 0.5 * scale_factor),
            )

        self._last_visible = incoming

    def _spring_back(self, duration: float):
        self.animate_to(1.0, duration=duration, bezier=self._bounce_bezier)
        return False  # don't repeat

    def _on_transition_running_changed(self, stack, _param):
        if not stack.get_transition_running():
            self._park_inactive()
        if stack.get_transition_running() or self._pending_overshoot is None:
            return
        overshoot = self._pending_overshoot
        self._pending_overshoot = None
        self._scale_x = overshoot
        self._scale_y = overshoot
        self.queue_resize()
        self.animate_to(1.0, duration=self._bounce_duration, bezier=self._bounce_bezier)
