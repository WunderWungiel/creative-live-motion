"""The Bayer-to-YUY2 conversion pipeline, with live image filters."""

import logging
import threading

import gi
gi.require_version('Gst', '1.0')
from gi.repository import GLib, Gst  # noqa: E402

from . import controls  # noqa: E402

log = logging.getLogger(__name__)
Gst.init(None)

RESTART_DELAY = 3
# A hung camera streams without an error but sends no frames. Without one for this
# long, restart the stream once. More restarts do not help: it needs a replug.
STALL_TIMEOUT_MS = 10000
# Starting the stream makes sq930x initialise the sensor over the bridge's
# internal bus. A motor command at the same time (the EEPROM read resets that
# bus) times out both and fails the stream. The gate, shared with the motor
# worker, keeps them apart: a start waits for the motor and holds the gate
# until the first frame, failure, or this many seconds.
GATE_TIMEOUT = 5
GATE_RETRY_MS = 200


def describe(src, sink):
    # sq930x leaves the frame interval unset. Use caps close to the measured 12.7 fps.
    return (f'v4l2src name=src device={src} io-mode=mmap '
            '! video/x-bayer,format=rggb,width=640,height=480,framerate=13/1 '
            '! bayer2rgb ! videobalance name=balance ! gamma name=gamma ! videoconvert '
            f'! video/x-raw,format=YUY2 ! v4l2sink device={sink} sync=false')


class Pipeline:
    """Runs on the GLib main loop. Restarts itself after errors."""

    def __init__(self, src, sink, desc=None, gate=None):
        self.desc = desc or describe(src, sink)
        self.gate = gate or threading.Lock()
        self.holding = False
        self.hold_lock = threading.Lock()
        self.gate_timer = None
        self.values = {}                  # (element, prop) -> float
        self.pipe = None
        self.watch = None
        self.restart_id = None
        self.starts = 0
        self.frames = 0
        self.stall_timer = None
        self.stalls = 0                   # checks in a row without a new frame

    def start(self):
        self.restart_id = None
        if not self.gate.acquire(blocking=False):
            self.restart_id = GLib.timeout_add(GATE_RETRY_MS, self.start)   # motor busy
            return False
        self.holding = True
        self.starts += 1
        try:
            self.pipe = Gst.parse_launch(self.desc)
        except GLib.Error as e:
            log.error('pipeline: %s', e.message)
            self._release_gate()
            self._schedule_restart()
            return False
        src = self.pipe.get_by_name('src')
        if src is not None:
            src.get_static_pad('src').add_probe(Gst.PadProbeType.BUFFER, self._on_buffer)
            self.stall_timer = GLib.timeout_add(STALL_TIMEOUT_MS, self._check_frames, self.frames)
        self.gate_timer = GLib.timeout_add_seconds(GATE_TIMEOUT, self._gate_timeout)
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

    def _on_buffer(self, pad, info):
        self.frames += 1                          # streaming thread
        self._release_gate()
        return Gst.PadProbeReturn.OK

    def _check_frames(self, seen):
        self.stall_timer = None
        if self.frames != seen:
            self.stalls = 0
        else:
            self.stalls += 1
            if self.stalls == 1:
                log.warning('pipeline: the camera sends no video, restarting the stream')
                self._teardown()
                self._schedule_restart()
                return False
            if self.stalls == 2:
                log.error('pipeline: the camera still sends no video, replug the camera')
        self.stall_timer = GLib.timeout_add(STALL_TIMEOUT_MS, self._check_frames, self.frames)
        return False

    def _gate_timeout(self):
        self.gate_timer = None
        self._release_gate()
        return False

    def _release_gate(self):
        with self.hold_lock:
            if self.holding:
                self.holding = False
                self.gate.release()

    def _teardown(self):
        if self.gate_timer is not None:
            GLib.source_remove(self.gate_timer)
            self.gate_timer = None
        if self.stall_timer is not None:
            GLib.source_remove(self.stall_timer)
            self.stall_timer = None
        self._release_gate()
        if self.pipe is None:
            return
        if self.watch is not None:
            GLib.source_remove(self.watch)
            self.watch = None
        self.pipe.set_state(Gst.State.NULL)
        self.pipe = None

    def _schedule_restart(self):
        if self.restart_id is None:
            # Not timeout_add_seconds: it rounds, by up to a second.
            self.restart_id = GLib.timeout_add(RESTART_DELAY * 1000, self.start)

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
