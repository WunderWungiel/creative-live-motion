"""Pan/tilt motor control for the Creative WebCam Live! Motion (USB 041e:4041).

A port of the motor code in the Windows driver P0870Dev.sys 1.11.02. Function
names in comments (FUN_xxxxxxxx) are that driver's addresses. Commands go to
endpoint 0 through usbfs, which works while sq930x streams video.

The driver has two motor paths: one polls USB, the other runs while streaming
and reads motor status from frame trailers (sq930x drops these). This follows
the streaming path, polling only the motor status register during a move:
GPIO reads while the motor runs stall the bridge for about a second.

Only one thread may use a Camera: the daemon's motor worker.
"""

import ctypes
import fcntl
import os
import struct
import time
from dataclasses import dataclass

REQUEST = 0x0C
OUT, IN = 0x40, 0xC0                       # vendor request, device recipient

PAN, TILT = 'pan', 'tilt'
# Degrees. Each axis has one limit switch: pan at its minimum, tilt at its
# maximum. Motor steps are half degrees.
PAN_MIN, PAN_MAX = -70, 70
TILT_MIN, TILT_MAX = -30, 30
# The driver reads a Speed registry value (2..26) that its INF never sets, so
# it always runs at 11. Only the low byte of the timer value takes effect,
# about 0.105 ms x (256 - low byte) per step: 11 gives 11.6 ms, but 4 and 8
# step at 2-4 ms and risk losing steps. Stay at 11.
SPEED = 11
MOVE_TIMEOUT = 7.0                         # FUN_00014b86: 7000 x 1 ms polls
# KeDelayExecutionThread(1 ms) sleeps one 15.6 ms Windows timer tick. Faster
# polling during capture crashes the bridge.
POLL_INTERVAL = 0.0156
MAX_FAILURES = 4                           # fifth timeout disables the motor

# GPIO port 3: bit 0x02 is sensor power (sq930x keeps it low, active),
# bit 0x10 is the LED (active low).
PORT3_POWERED = 0xFD
LED_BIT = 0x10


def clamp(pan, tilt):
    return (max(PAN_MIN, min(PAN_MAX, int(pan))),
            max(TILT_MIN, min(TILT_MAX, int(tilt))))


class UsbCtrl(ctypes.Structure):
    _fields_ = [('bRequestType', ctypes.c_uint8), ('bRequest', ctypes.c_uint8),
                ('wValue', ctypes.c_uint16), ('wIndex', ctypes.c_uint16),
                ('wLength', ctypes.c_uint16), ('timeout', ctypes.c_uint32),
                ('data', ctypes.c_void_p)]


# _IOWR('U', 0, struct usbdevfs_ctrltransfer)
USBDEVFS_CONTROL = (3 << 30) | (ctypes.sizeof(UsbCtrl) << 16) | (ord('U') << 8)


class PtzError(Exception):
    pass


def usb_node_for_video(video_node, sysfs_root='/sys'):
    """Return the usbfs node of the USB device that owns a V4L2 node."""
    name = os.path.basename(video_node)
    d = os.path.join(sysfs_root, 'class/video4linux', name, 'device')
    try:
        d = os.path.realpath(d, strict=True)
    except OSError:
        raise PtzError(f'{video_node}: no such video device') from None
    while d not in ('/', sysfs_root) and len(d) > len(sysfs_root):
        try:
            with open(os.path.join(d, 'busnum')) as f:
                bus = int(f.read())
            with open(os.path.join(d, 'devnum')) as f:
                dev = int(f.read())
        except (OSError, ValueError):
            d = os.path.dirname(d)
            continue
        return f'/dev/bus/usb/{bus:03d}/{dev:03d}'
    raise PtzError(f'{video_node}: not a USB device')


class Camera:
    def __init__(self, node):
        self.fd = os.open(node, os.O_RDWR | os.O_CLOEXEC)

    def ctrl(self, direction, value, index=0, data=b'', length=0):
        n = length if direction == IN else len(data)
        buf = ctypes.create_string_buffer(bytes(data), max(n, 1))
        req = UsbCtrl(direction, REQUEST, value, index, n, 1000,
                      ctypes.addressof(buf) if n else None)
        try:
            fcntl.ioctl(self.fd, USBDEVFS_CONTROL, req)
        except OSError as e:
            raise PtzError(f'USB request {value:#06x} failed: {e.strerror}') from e
        return buf.raw[:n]

    # FUN_00013f68
    def set_speed(self, speed):
        period = (0xFFFF - speed * 2500) & 0xFFFF
        self.ctrl(OUT, 0x001B, data=bytes([0x10, 0]) + struct.pack('<H', period)
                  + bytes([1, 3, 2, 0, 0, 0, 0, 0]))

    # FUN_00014b86, command part. 0x20/0x10 run until the switch.
    def motor_command(self, axis, seek, direction=0, steps=0):
        if seek:
            payload = bytes([0x20 if axis == PAN else 0x10, 1, 0xF8, 0x04])
        else:
            payload = bytes([0x02 if axis == PAN else 0x01, direction]) \
                + struct.pack('<H', steps & 0xFFFF)
        self.ctrl(OUT, 0x011B, data=payload + bytes(4))

    # FUN_00014042: bit 0 pan moving, bit 4 tilt moving
    def moving(self):
        b = self.ctrl(IN, 0x031B, length=1)[0]
        return bool(b & 0x01), bool(b & 0x10)

    # FUN_00013fe8: called by the driver to stop the motor after a timeout
    def stop(self):
        self.ctrl(IN, 0x021B, length=4)

    # FUN_00014192. Only call while the motor is idle.
    def at_switch(self, axis):
        if axis == PAN:
            return not self.ctrl(IN, 0x0305, length=1)[0] & 0x01
        return not (self.ctrl(IN, 0x0105, length=1)[0] >> 2) & 0x01

    # FUN_0001434c
    def set_led(self, on):
        port3 = PORT3_POWERED & ~LED_BIT if on else PORT3_POWERED
        self.ctrl(OUT, 0x0305, port3 << 8)

    # FUN_0001424c(dev, 1, 1, 1): off, 250 ms, on, 250 ms
    def blink_led(self):
        for on in (False, True):
            self.set_led(on)
            time.sleep(0.25)

    # FUN_00016004 + FUN_00016196: I2C EEPROM at 0x50. Idle motor only.
    def read_eeprom(self, addr, length):
        self.ctrl(OUT, 0x0305, (PORT3_POWERED & ~LED_BIT) << 8)
        for level in (0xFC,) * 3 + (0xFE,) * 3 + (0xFF,) * 3:
            self.ctrl(OUT, 0x0105, level << 8)
        return self.ctrl(IN, 0x5002, addr, length=length)

    # FUN_000154e0: per-unit offsets in motor steps
    def read_offsets(self):
        result = []
        for addr in (5, 7):
            value = struct.unpack('<h', self.read_eeprom(addr, 2))[0]
            result.append(0 if value == -1 else max(value, -19))
        return result


@dataclass
class PtzState:
    """Driver device-extension fields. Valid for one daemon lifetime."""
    calibrated: bool = False
    pan: int = 0              # +0x160
    tilt: int = 0             # +0x164
    pan_offset: int = 0       # +0x1a2
    tilt_offset: int = 0      # +0x1a4
    failures: int = 0         # +0x1a6
    disabled: bool = False    # +0x1a8
    led: bool = True          # +0x184


class Motor:
    def __init__(self, cam, state, sleep=time.sleep, clock=time.monotonic):
        self.cam = cam
        self.s = state
        self.sleep = sleep
        self.clock = clock

    def _run(self, axis, seek, direction=0, steps=0):
        """Start a motor command and wait for both axes to stop."""
        if self.s.disabled:
            raise PtzError('motor disabled after repeated timeouts; replug the camera')
        self.cam.set_speed(SPEED)
        self.cam.motor_command(axis, seek, direction, steps)
        limit = MOVE_TIMEOUT
        start = self.clock()
        self.sleep(POLL_INTERVAL)
        while any(self.cam.moving()):
            if self.clock() - start > limit:
                self._timeout()
            self.sleep(POLL_INTERVAL)

    def _timeout(self):
        # FUN_00014b86 / per-frame handler: count, stop, maybe disable.
        self.s.failures += 1
        self.s.calibrated = False
        if self.s.failures > MAX_FAILURES:
            self.s.disabled = True
            self.cam.set_led(False)
        self.cam.stop()
        raise PtzError('motor did not stop in time; position lost')

    def _seek(self, axis):
        self._run(axis, seek=True)
        if not self.cam.at_switch(axis):
            return False                       # driver: STATUS_IO_DEVICE_ERROR
        self.cam.blink_led()
        self.s.led = True
        return True

    def move(self, axis, delta):
        """FUN_00014e42. Relative move in degrees, clamped to the range."""
        if self.s.disabled:
            raise PtzError('motor disabled after repeated timeouts; replug the camera')
        if delta == 0:
            return True
        found = True
        if axis == PAN:
            pos, lo, hi, offset = self.s.pan, PAN_MIN, PAN_MAX, self.s.pan_offset
            if delta < 0:
                if pos == lo:
                    return True
                if delta <= lo - pos:
                    found = self._seek(PAN)
                    new = lo
                else:
                    self._run(PAN, False, 1, -delta * 2)
                    new = pos + delta
            else:
                if pos == hi:
                    return True
                extra = offset if pos == lo else 0
                if delta >= hi - pos:
                    self._run(PAN, False, 0, (hi - pos) * 2 + offset + extra)
                    new = hi
                else:
                    self._run(PAN, False, 0, delta * 2 + extra)
                    new = pos + delta
            # Per-frame handler: a move toward the switch that ends on it
            # puts the camera at the limit.
            if delta < 0 and new != lo and self.cam.at_switch(PAN):
                new = lo
            self.s.pan = new
        else:
            pos, lo, hi, offset = self.s.tilt, TILT_MIN, TILT_MAX, self.s.tilt_offset
            if delta < 0:
                if pos == lo:
                    return True
                extra = offset if pos == hi else 0
                if delta <= lo - pos:
                    self._run(TILT, False, 0, (pos - lo) * 2 + offset + extra)
                    new = lo
                else:
                    self._run(TILT, False, 0, -delta * 2 + extra)
                    new = pos + delta
            else:
                if pos == hi:
                    return True
                if delta >= hi - pos:
                    found = self._seek(TILT)
                    new = hi
                else:
                    self._run(TILT, False, 1, delta * 2)
                    new = pos + delta
            # The driver tests the pan position here, a bug; use tilt.
            if delta > 0 and new != hi and self.cam.at_switch(TILT):
                new = hi
            self.s.tilt = new
        return found

    def calibrate(self):
        """FUN_000154e0 + FUN_0001517e: find both switches, then centre."""
        self.s.calibrated = False
        self.s.pan_offset, self.s.tilt_offset = self.cam.read_offsets()
        self.cam.set_led(True)
        self.s.led = True
        if self.cam.at_switch(PAN):
            self.move(PAN, 30)
        pan_found = self.move(PAN, -140)
        self.s.pan = PAN_MIN
        if self.cam.at_switch(TILT):
            self.move(TILT, -30)
        tilt_found = self.move(TILT, 60)
        self.s.tilt = TILT_MAX
        self.move(PAN, 70)
        self.move(TILT, -30)
        if not (pan_found and tilt_found):
            missing = [n for n, ok in ((PAN, pan_found), (TILT, tilt_found)) if not ok]
            raise PtzError(f'limit switch not found for {" and ".join(missing)}')
        self.s.calibrated = True

    def goto(self, pan, tilt):
        """Absolute move in degrees, pan first, clamped to the range."""
        pan, tilt = clamp(pan, tilt)
        self.move(PAN, pan - self.s.pan)
        self.move(TILT, tilt - self.s.tilt)
