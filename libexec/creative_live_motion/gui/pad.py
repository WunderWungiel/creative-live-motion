"""The position pad: the camera's 140° × 60° range, drawn to scale."""

import time

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPalette, QPen
from PyQt6.QtWidgets import QSizePolicy, QWidget

from .. import ptz

PAN_SPAN = ptz.PAN_MAX - ptz.PAN_MIN
TILT_SPAN = ptz.TILT_MAX - ptz.TILT_MIN
# Estimate for the moving dot. The motor reports only moving or idle.
SECONDS_PER_DEGREE = 0.023
MARGIN = 8


def pad_rect(bounds):
    """The largest PAN_SPAN:TILT_SPAN rectangle centred in bounds."""
    w = min(bounds.width(), bounds.height() * PAN_SPAN / TILT_SPAN)
    h = w * TILT_SPAN / PAN_SPAN
    return QRectF(bounds.center().x() - w / 2, bounds.center().y() - h / 2, w, h)


def to_degrees(rect, point):
    pan = ptz.PAN_MIN + (point.x() - rect.left()) / rect.width() * PAN_SPAN
    tilt = ptz.TILT_MAX - (point.y() - rect.top()) / rect.height() * TILT_SPAN
    return (max(ptz.PAN_MIN, min(ptz.PAN_MAX, round(pan))),
            max(ptz.TILT_MIN, min(ptz.TILT_MAX, round(tilt))))


def to_point(rect, pan, tilt):
    return QPointF(rect.left() + (pan - ptz.PAN_MIN) / PAN_SPAN * rect.width(),
                   rect.top() + (ptz.TILT_MAX - tilt) / TILT_SPAN * rect.height())


def _toward(value, goal, step):
    if abs(goal - value) <= step:
        return goal
    return value + step if goal > value else value - step


class PositionPad(QWidget):
    target_chosen = pyqtSignal(int, int)
    nudged = pyqtSignal(int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.position = (0, 0)
        self.target = (0, 0)
        self.estimate = [0, 0]
        self.moving = False
        self.last_chosen = None
        self.last_tick = None
        self.timer = QTimer(self, interval=30)
        self.timer.timeout.connect(self._tick)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(280, 120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setToolTip('Click or drag to aim the camera. Arrow keys nudge it.')

    def area(self):
        return pad_rect(QRectF(self.rect()).adjusted(MARGIN, MARGIN, -MARGIN, -MARGIN))

    # State from the daemon

    def set_position(self, pan, tilt):
        self.position = (pan, tilt)
        if not self.moving:
            self.estimate = [pan, tilt]
        elif pan == self.target[0]:
            self.estimate[0] = pan              # pan finished; tilt is next
        self.update()

    def set_target(self, pan, tilt):
        self.target = (pan, tilt)
        self.update()

    def set_moving(self, moving):
        self.moving = moving
        if moving:
            self.last_tick = time.monotonic()
            self.timer.start()
        else:
            self.timer.stop()
            self.estimate = list(self.position)
        self.update()

    def advance(self, seconds):
        """Move the estimate toward the target: pan first, like the daemon."""
        step = seconds / SECONDS_PER_DEGREE
        if self.estimate[0] != self.target[0]:
            before = self.estimate[0]
            self.estimate[0] = _toward(before, self.target[0], step)
            step -= abs(self.estimate[0] - before)
        if step > 0 and self.estimate[0] == self.target[0]:
            self.estimate[1] = _toward(self.estimate[1], self.target[1], step)

    def _tick(self):
        now = time.monotonic()
        self.advance(now - self.last_tick)
        self.last_tick = now
        self.update()

    # Input

    def choose(self, point):
        target = to_degrees(self.area(), point)
        if target != self.last_chosen:
            self.last_chosen = target
            self.set_target(*target)
            self.target_chosen.emit(*target)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.last_chosen = None
            self.choose(event.position())

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            self.choose(event.position())

    def keyPressEvent(self, event):
        keys = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0),
                Qt.Key.Key_Up: (0, 1), Qt.Key.Key_Down: (0, -1)}
        if event.key() in keys:
            self.nudged.emit(*keys[event.key()])
        else:
            super().keyPressEvent(event)

    # Drawing

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pal = self.palette()
        r = self.area()
        enabled = self.isEnabled()
        base = pal.color(QPalette.ColorRole.Base)
        text = pal.color(QPalette.ColorRole.Text)
        accent = pal.color(QPalette.ColorRole.Highlight)
        if not enabled:
            accent = pal.color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text)

        path = QPainterPath()
        path.addRoundedRect(r, 6, 6)
        p.fillPath(path, base)
        p.setClipPath(path)

        grid = QColor(text)
        grid.setAlpha(28)
        p.setPen(QPen(grid, 1))
        for pan in range(ptz.PAN_MIN + 10, ptz.PAN_MAX, 10):
            x = to_point(r, pan, 0).x()
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
        for tilt in range(ptz.TILT_MIN + 10, ptz.TILT_MAX, 10):
            y = to_point(r, 0, tilt).y()
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
        grid.setAlpha(70)
        p.setPen(QPen(grid, 1))
        c = to_point(r, 0, 0)
        p.drawLine(QPointF(c.x(), r.top()), QPointF(c.x(), r.bottom()))
        p.drawLine(QPointF(r.left(), c.y()), QPointF(r.right(), c.y()))

        label = QColor(text)
        label.setAlpha(120)
        p.setPen(label)
        f = p.font()
        f.setPointSizeF(f.pointSizeF() * 0.85)
        p.setFont(f)
        flags = Qt.AlignmentFlag
        # Beside the centre lines, not on them.
        above = QRectF(r.left() + 6, r.top(), r.width() - 12, c.y() - r.top() - 2)
        p.drawText(above, flags.AlignLeft | flags.AlignBottom, f'{ptz.PAN_MIN}°')
        p.drawText(above, flags.AlignRight | flags.AlignBottom, f'+{ptz.PAN_MAX}°')
        right = QRectF(c.x() + 5, r.top() + 3, r.right() - c.x() - 5, r.height() - 6)
        p.drawText(right, flags.AlignLeft | flags.AlignTop, f'+{ptz.TILT_MAX}°')
        p.drawText(right, flags.AlignLeft | flags.AlignBottom, f'{ptz.TILT_MIN}°')

        if tuple(self.estimate) != self.target:
            ring = QColor(accent)
            p.setPen(QPen(ring, 2, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(to_point(r, *self.target), 9, 9)
        dot = to_point(r, *self.estimate)
        p.setPen(QPen(base, 2))
        p.setBrush(accent)
        p.drawEllipse(dot, 7, 7)

        p.setClipping(False)
        if self.hasFocus():
            focus = QColor(accent)
            focus.setAlpha(140)
            p.setPen(QPen(focus, 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r.adjusted(-1, -1, 1, 1), 7, 7)
