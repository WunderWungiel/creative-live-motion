"""V4L2 control ioctls for the sq930x capture node (exposure, gain)."""

import fcntl
import struct

CONTROL = struct.Struct('<Ii')                   # struct v4l2_control
QUERYCTRL = struct.Struct('<II32siiiiI2I')       # struct v4l2_queryctrl


def _iowr(nr, size):
    return (3 << 30) | (size << 16) | (ord('V') << 8) | nr


VIDIOC_G_CTRL = _iowr(27, CONTROL.size)
VIDIOC_S_CTRL = _iowr(28, CONTROL.size)
VIDIOC_QUERYCTRL = _iowr(36, QUERYCTRL.size)


def query(fd, cid):
    """Return (min, max, step, default) of a control."""
    buf = bytearray(QUERYCTRL.pack(cid, 0, b'', 0, 0, 0, 0, 0, 0, 0))
    fcntl.ioctl(fd, VIDIOC_QUERYCTRL, buf)
    _, _, _, lo, hi, step, default, _, _, _ = QUERYCTRL.unpack(buf)
    return lo, hi, step, default


def get(fd, cid):
    buf = bytearray(CONTROL.pack(cid, 0))
    fcntl.ioctl(fd, VIDIOC_G_CTRL, buf)
    return CONTROL.unpack(buf)[1]


def set(fd, cid, value):
    fcntl.ioctl(fd, VIDIOC_S_CTRL, bytearray(CONTROL.pack(cid, value)))
