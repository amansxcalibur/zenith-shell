from gi.repository import GLib

REFRESH_DELAY_MS = 40


class WindowEventsMixin:
    on_windows_changed = None
    refresh_source = None

    def notify_windows_changed(self, *_):
        # focus and window events come in bursts, one refresh covers them
        if self.refresh_source is None:
            self.refresh_source = GLib.timeout_add(
                REFRESH_DELAY_MS, self.refresh_windows
            )

    def refresh_windows(self):
        self.refresh_source = None
        if self.on_windows_changed:
            self.on_windows_changed()
        return False
