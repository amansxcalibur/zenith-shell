from loguru import logger

from fabric.core.service import Signal
from fabric.utils.helpers import idle_add
from fabric.hyprland import widgets as fabric_hyprland_widgets
from fabric.hyprland.service import Hyprland as FabricHyprland

from gi.repository import Gio, GLib  # type: ignore

RECONNECT_INTERVAL_S = 1


# hyprland hangs up when we read events too slowly, so reconnect
class Hyprland(FabricHyprland):
    @Signal
    def reconnected(self): ...

    def do_handle_events_socket(self, socket_addr: Gio.UnixSocketAddress) -> bool:
        return self._read_events(Gio.SocketClient().connect(socket_addr))

    def _read_events(self, conn: Gio.SocketConnection) -> bool:
        reader = Gio.DataInputStream.new(conn.get_input_stream())
        try:
            # empty means it hung up
            while event := reader.read_line()[0]:
                if b">>" in event:
                    idle_add(self.do_handle_raw_event, event)
        except GLib.Error as e:
            logger.warning("[HyprlandService] event socket failed: {}", e)
        logger.warning("[HyprlandService] lost the event socket, reconnecting")
        GLib.timeout_add_seconds(RECONNECT_INTERVAL_S, self._reconnect)
        return False

    def _reconnect(self) -> bool:
        try:
            conn = Gio.SocketClient().connect(self.EVENTS_SOCKET)
        except GLib.Error:
            return True
        self.event_socket_thread = GLib.Thread.new(
            "hyprland-socket-service", self._read_events, conn
        )
        # hyprland only sends changes, the widgets have to catch up
        self.reconnected()
        return False


def get_hyprland_connection() -> Hyprland:
    if fabric_hyprland_widgets.connection is None:
        fabric_hyprland_widgets.connection = Hyprland()
    return fabric_hyprland_widgets.connection


fabric_hyprland_widgets.get_hyprland_connection = get_hyprland_connection
