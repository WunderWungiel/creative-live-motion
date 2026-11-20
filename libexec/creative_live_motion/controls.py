"""Image controls: sq930x V4L2 controls plus software filters in the pipeline.

The Windows driver applies brightness, contrast and the rest in software too
(it stores them and sends no USB request), so filters lose nothing.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Control:
    name: str
    min: int
    max: int
    step: int
    default: int
    kind: str                  # 'v4l2' or 'software'
    cid: int = 0               # V4L2 control id
    element: str = ''          # pipeline element name
    prop: str = ''             # element property
    scale: int = 100           # element value = control value / scale


def _sw(name, lo, hi, default, element, prop):
    return Control(name, lo, hi, 1, default, 'software', element=element, prop=prop)


SOFTWARE = [
    _sw('brightness', -100, 100, 0, 'balance', 'brightness'),
    _sw('contrast', 0, 200, 100, 'balance', 'contrast'),
    _sw('saturation', 0, 200, 100, 'balance', 'saturation'),
    _sw('hue', -100, 100, 0, 'balance', 'hue'),
    _sw('gamma', 10, 300, 100, 'gamma', 'gamma'),
]

HARDWARE = {'exposure': 0x00980911, 'gain': 0x00980913}


def hardware(name, lo, hi, step, default):
    return Control(name, lo, hi, step, default, 'v4l2', cid=HARDWARE[name])


def by_name(controls):
    return {c.name: c for c in controls}


def clamp(ctrl, value):
    return max(ctrl.min, min(ctrl.max, int(value)))


def element_value(ctrl, value):
    return value / ctrl.scale
