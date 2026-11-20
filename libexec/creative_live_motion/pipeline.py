"""The Bayer-to-YUY2 conversion pipeline, with live image filters."""

import logging

import gi
gi.require_version('Gst', '1.0')
from gi.repository import GLib, Gst  # noqa: E402

from . import controls  # noqa: E402

log = logging.getLogger(__name__)
Gst.init(None)

RESTART_DELAY = 3


def describe(src, sink):
    # sq930x leaves the frame interval unset. Use caps close to the measured 12.7 fps.
    return (f'v4l2src device={src} io-mode=mmap '
            '! video/x-bayer,format=rggb,width=640,height=480,framerate=13/1 '
            '! bayer2rgb ! videobalance name=balance ! gamma name=gamma ! videoconvert '
            f'! video/x-raw,format=YUY2 ! v4l2sink device={sink} sync=false')


class Pipeline:
    """Runs on the GLib main loop. Restarts itself after errors."""

    def __init__(self, src, sink, desc=None):
        self.desc = desc or describe(src, sink)
        self.values = {}                  # (element, prop) -> float
        self.pipe = None
        self.watch = None
        self.restart_id = None
        self.starts = 0

    def start(self):
        self.restart_id = None
        self.starts += 1
        try:
            self.pipe = Gst.parse_launch(self.desc)
        except GLib.Error as e:
            log.error('pipeline: %s', e.message)
            self._schedule_restart()
            return False
        for (element, prop), value in self.values.items():
            self._apply(element, prop, value)
        bus = self.pipe.get_bus()
        self.watch = bus.add_watch(GLib.PRIORITY_DEFAULT, self._on_message)
        if self.pipe.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            log.error('pipeline: cannot start')
            self._teardown()
            self._schedule_restart()
        return False

    def stop(self):
        if self.restart_id is not None:
            GLib.source_remove(self.restart_id)
            self.restart_id = None
        self._teardown()

    def set_software(self, ctrl, value):
        v = controls.element_value(ctrl, value)
        self.values[(ctrl.element, ctrl.prop)] = v
        if self.pipe is not None:
            self._apply(ctrl.element, ctrl.prop, v)

    def _apply(self, element, prop, value):
        el = self.pipe.get_by_name(element)
        if el is not None:
            el.set_property(prop, value)

    def _teardown(self):
        if self.pipe is None:
            return
        if self.watch is not None:
            GLib.source_remove(self.watch)
            self.watch = None
        self.pipe.set_state(Gst.State.NULL)
        self.pipe = None

    def _schedule_restart(self):
        if self.restart_id is None:
            self.restart_id = GLib.timeout_add_seconds(RESTART_DELAY, self.start)

    def _on_message(self, bus, msg):
        if msg.type == Gst.MessageType.ERROR:
            err, debug = msg.parse_error()
            log.error('pipeline: %s (%s)', err.message, debug)
        elif msg.type == Gst.MessageType.EOS:
            log.error('pipeline: end of stream')
        else:
            return True
        self.watch = None                 # returning False removes it
        self._teardown()
        self._schedule_restart()
        return False
