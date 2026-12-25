"""The motor worker: the only thread that talks to the camera over usbfs.

Requests never queue. A new target replaces the pending one, so a dragged
pointer or a held key ends at the last target with few motor commands, and
the camera never gets a command while it moves.
"""

import logging
import threading

from . import ptz

log = logging.getLogger(__name__)


class MotorWorker:
    def __init__(self, motor, on_change=lambda snapshot: None, gate=None):
        """on_change(snapshot) may be called from any thread.

        gate is held during every action; the pipeline holds it while the
        stream starts (see pipeline.GATE_TIMEOUT).
        """
        self.motor = motor
        self.gate = gate or threading.Lock()
        self.s = motor.s
        self.on_change = on_change
        self.cond = threading.Condition()
        self.target = None                      # pending (pan, tilt)
        self.want_calibrate = False
        self.want_led = None
        self.led = self.s.led                   # last requested LED state
        self.target_pan, self.target_tilt = self.s.pan, self.s.tilt
        self.state = 'disabled' if self.s.disabled else 'idle'
        self.error = ''
        self.working = False
        self.stopping = False
        self.thread = threading.Thread(target=self._loop, name='motor', daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        with self.cond:
            self.stopping = True
            self.cond.notify()
        if self.thread.is_alive():
            self.thread.join()

    def alive(self):
        return self.thread.is_alive()

    def busy(self):
        with self.cond:
            return self.working or self._has_work()

    def snapshot(self):
        with self.cond:
            return self._snapshot()

    def _snapshot(self):
        return {'pan': self.s.pan, 'tilt': self.s.tilt,
                'target_pan': self.target_pan, 'target_tilt': self.target_tilt,
                'state': self.state, 'calibrated': self.s.calibrated,
                'led': self.s.led, 'error': self.error}

    def _request(self, update):
        with self.cond:
            update()
            self.cond.notify()
            snap = self._snapshot()
        self.on_change(snap)

    def goto(self, pan, tilt):
        def update():
            self.target = ptz.clamp(pan, tilt)
            self.target_pan, self.target_tilt = self.target
        self._request(update)

    def move(self, dpan, dtilt):
        """Relative to the pending target, so repeated nudges add up."""
        def update():
            self.target = ptz.clamp(self.target_pan + dpan, self.target_tilt + dtilt)
            self.target_pan, self.target_tilt = self.target
        self._request(update)

    def calibrate(self):
        def update():
            self.want_calibrate = True
        self._request(update)

    def set_led(self, on):
        def update():
            self.want_led = bool(on)
        self._request(update)

    def _has_work(self):
        return self.want_calibrate or self.want_led is not None or self.target is not None

    def _take(self):
        """Pick the next action under the lock. Calibration goes first."""
        if self.want_calibrate or (self.target is not None and not self.s.calibrated):
            self.want_calibrate = False
            self.state = 'calibrating'
            return ('calibrate',)
        if self.want_led is not None:
            on, self.want_led = self.want_led, None
            return ('led', on)
        target, self.target = self.target, None
        self.state = 'moving'
        return ('goto',) + target

    def _emit(self):
        with self.cond:
            snap = self._snapshot()
        self.on_change(snap)

    def _loop(self):
        while True:
            with self.cond:
                while not self.stopping and not self._has_work():
                    self.cond.wait()
                if self.stopping:
                    return
                action = self._take()
                self.working = True
            self._emit()
            try:
                with self.gate:
                    self._perform(action)
                    self._restore_led()
            except ptz.PtzError as e:
                log.error('motor: %s', e)
                with self.cond:
                    self.s.calibrated = False   # position can no longer be trusted
                    if action[0] == 'calibrate':
                        self.target = None      # or it would calibrate again, forever
                    self.error = str(e)
                    self.state = 'disabled' if self.s.disabled else 'error'
                    self.working = False
            else:
                with self.cond:
                    self.error = ''
                    self.state = 'disabled' if self.s.disabled else 'idle'
                    self.working = False
            self._emit()

    def _restore_led(self):
        """Seeking a limit switch blinks the LED and leaves it on, as in Windows."""
        if self.s.led != self.led:
            self.motor.cam.set_led(self.led)
            self.s.led = self.led

    def _perform(self, action):
        clock = self.motor.clock
        if action[0] == 'calibrate':
            start = clock()
            self.motor.calibrate()
            log.debug('calibrated in %.2f s', clock() - start)
            with self.cond:
                if self.target is None:
                    self.target_pan, self.target_tilt = self.s.pan, self.s.tilt
            return
        if action[0] == 'led':
            self.led = action[1]
            self.motor.cam.set_led(self.led)
            self.s.led = self.led
            return
        _, pan, tilt = action
        for axis, want in ((ptz.PAN, pan), (ptz.TILT, tilt)):
            before = getattr(self.s, axis)
            if want == before:
                continue
            start = clock()
            self.motor.move(axis, want - before)
            log.debug('%s %d→%d in %.2f s', axis, before, getattr(self.s, axis),
                      clock() - start)
            self._emit()
            with self.cond:
                if self.target is not None:
                    return                      # newer target: go there instead
