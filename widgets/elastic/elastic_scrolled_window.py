import math

from fabric.widgets.scrolledwindow import ScrolledWindow

from services.animator import Animator, CubicBezierCurves

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # type: ignore


class ElasticScrolledWindow(ScrolledWindow):
    MAX_STRETCH_OF_HEIGHT = 0.06
    PULL_SOFTNESS = 4.0  # higher takes more wheel notches to stretch out
    RELEASE_DELAY_MS = 120
    SPRING_SECONDS = 0.35

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._pull = 0.0  # signed: < 0 past the top, > 0 past the bottom
        self._stretch = 0.0
        self._release_id: int | None = None
        self._spring = Animator(
            bezier_curve=CubicBezierCurves.STANDARD,
            duration=self.SPRING_SECONDS,
            tick_widget=self,
        )
        self._spring.connect("notify::value", self._on_spring_value)

        self.add_events(Gdk.EventMask.SCROLL_MASK | Gdk.EventMask.SMOOTH_SCROLL_MASK)
        self.connect("scroll-event", self._on_scroll)

        self._click_guard = Gtk.GestureMultiPress.new(self)
        self._click_guard.set_button(0)
        self._click_guard.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        self._click_guard.connect("pressed", self._on_press)

    def _on_scroll(self, _widget, event) -> bool:
        delta_y = self._get_delta_y(event)
        if event.is_scroll_stop_event():
            self._spring_back()
            return False
        if not delta_y:
            return False

        if self._pull and (self._pull > 0) != (delta_y > 0):
            # scrolling back eats the stretch before the content moves
            is_unstretched = abs(delta_y) >= abs(self._pull)
            self._set_pull(0.0 if is_unstretched else self._pull + delta_y)
            self._schedule_release()
            return True

        if not self._is_at_edge(delta_y):
            return False

        self._set_pull(self._pull + delta_y)
        self._schedule_release()
        return False

    @staticmethod
    def _get_delta_y(event) -> float:
        has_deltas, _, delta_y = event.get_scroll_deltas()
        if has_deltas:
            return delta_y
        has_direction, direction = event.get_scroll_direction()
        if has_direction and direction == Gdk.ScrollDirection.UP:
            return -1.0
        if has_direction and direction == Gdk.ScrollDirection.DOWN:
            return 1.0
        return 0.0

    def _is_at_edge(self, delta_y: float) -> bool:
        adjustment = self.get_vadjustment()
        if delta_y < 0:
            return adjustment.get_value() <= adjustment.get_lower()
        bottom = adjustment.get_upper() - adjustment.get_page_size()
        return adjustment.get_value() >= bottom

    def _set_pull(self, pull: float):
        self._spring.pause()
        self._pull = pull
        stretch = self.MAX_STRETCH_OF_HEIGHT * (
            1 - math.exp(-abs(pull) / self.PULL_SOFTNESS)
        )
        self._stretch = math.copysign(stretch, pull)  # fancy
        self.queue_draw()

    def _schedule_release(self):
        if self._release_id is not None:
            GLib.source_remove(self._release_id)
        self._release_id = GLib.timeout_add(self.RELEASE_DELAY_MS, self._spring_back)

    def _spring_back(self):
        self._release_id = None
        if self._stretch:
            self._pull = 0.0
            self._spring.pause()
            self._spring.min_value = self._stretch
            self._spring.max_value = 0.0
            self._spring.value = self._stretch
            self._spring.play()
        return False

    def _on_spring_value(self, *_):
        self._stretch = self._spring.value
        self.queue_draw()

    def _on_press(self, gesture, *_):
        # drawn stretched but clicked unstretched, so skip clicks till it settles
        if self._get_stretch_px():
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        else:
            gesture.set_state(Gtk.EventSequenceState.DENIED)

    def _get_stretch_px(self) -> int:
        # whole-pixel steps, or cairo caches text glyphs at every frame's scale
        return round(abs(self._stretch) * self.get_allocated_height())

    def do_draw(self, cr) -> bool:
        stretch_px = self._get_stretch_px()
        if not stretch_px:
            return Gtk.ScrolledWindow.do_draw(self, cr)
        height = self.get_allocated_height()

        # pin the edge being pulled, stretch away from it
        anchor_y = height if self._stretch > 0 else 0
        cr.save()
        cr.translate(0, anchor_y)
        cr.scale(1, 1 + stretch_px / height)
        cr.translate(0, -anchor_y)
        Gtk.ScrolledWindow.do_draw(self, cr)
        cr.restore()
        return False

    def do_unrealize(self):
        if self._release_id is not None:
            GLib.source_remove(self._release_id)
            self._release_id = None
        self._spring.pause()
        return Gtk.ScrolledWindow.do_unrealize(self)
