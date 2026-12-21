import json
import functools
from loguru import logger

from fabric.utils.helpers import idle_add
from fabric.niri.service import Niri as FabricNiri

from gi.repository import Gio, GLib  # type: ignore

RECONNECT_INTERVAL_S = 1


# niri hangs up when we read events too slowly, so reconnect
class Niri(FabricNiri):
    def do_handle_event_socket_task(self) -> bool:
        try:
            self._event_writer.put_string('"EventStream"\n', None)
            self._event_reader.read_line()  # just the ok
            # empty means it hung up
            while event := self._event_reader.read_line()[0]:
                idle_add(self.do_handle_raw_event, event)
        except GLib.Error as e:
            logger.warning("[NiriService] event stream failed: {}", e)
        logger.warning("[NiriService] lost the event stream, reconnecting")
        GLib.timeout_add_seconds(RECONNECT_INTERVAL_S, self._reconnect)
        return False

    def _reconnect(self) -> bool:
        try:
            self._event_conn = Gio.SocketClient().connect(self.SOCKET)
        except GLib.Error:
            return True
        self._event_writer = Gio.DataOutputStream.new(self._event_conn.get_output_stream())
        self._event_reader = Gio.DataInputStream.new(self._event_conn.get_input_stream())
        # niri resends the full state, widgets catch up on their own
        self.event_socket_thread = GLib.Thread.new(
            "niri-socket-service", self.do_handle_event_socket_task
        )
        return False


@functools.cache
def get_niri_connection() -> Niri:
    return Niri()


def query(request: str):
    reply = get_niri_connection().send_command(request)
    try:
        return json.loads(reply.reply)["Ok"][request]
    except (ValueError, KeyError, TypeError):
        logger.warning("niri didn't answer {}: {}", request, reply.reply)
        return None


def send_action(action: str, **fields) -> bool:
    return get_niri_connection().send_command({"Action": {action: fields}}).is_ok
