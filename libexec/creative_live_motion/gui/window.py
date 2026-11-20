"""The control window: aim the camera and adjust the picture."""

import json
import sys

from PyQt6.QtCore import QSettings, Qt, QTimer
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFormLayout, QGridLayout,
                             QGroupBox, QHBoxLayout, QInputDialog, QLabel, QMainWindow,
                             QMenu, QPushButton, QSlider, QToolButton, QVBoxLayout, QWidget)

from .pad import PositionPad
from .preview import Preview, find_device

STEPS = ['1°', '5°', '10°']
SEND_DELAY_MS = 50
NOT_CONNECTED = ("Camera not connected. Plug it in, or check "
                 "<code>systemctl --user status 'creative-live-motion@*'</code>.")


def signed(value):
    return f'{value:+d}°' if value else '0°'


class MainWindow(QMainWindow):
    def __init__(self, client, settings=None, preview_find=find_device):
        super().__init__()
        self.client = client
        self.settings = settings or QSettings('creative-live-motion', 'gui')
        self.motor = {}
        self.sliders = {}
        self.value_labels = {}
        self.pending = {}
        self.preset_buttons = {}
        self.presets = self._load_presets()
        self.setWindowTitle('Creative Live! Motion')
        self.setWindowIcon(QIcon.fromTheme('camera-web'))

        self.status = QLabel(NOT_CONNECTED)
        self.status.setTextFormat(Qt.TextFormat.RichText)
        self.status.setWordWrap(True)
        self.show_preview = QCheckBox('Preview')
        self.show_preview.setToolTip('Show what other apps receive from the camera')
        self.show_preview.toggled.connect(self._toggle_preview)
        self.preview = Preview(find=preview_find)
        self.preview.hide()
        self.controls_box = QWidget()
        header = QHBoxLayout()
        header.addWidget(self.status, 1)
        header.addWidget(self.show_preview)
        root = QVBoxLayout()
        root.addLayout(header)
        root.addWidget(self.preview, 2)
        root.addWidget(self.controls_box, 1)
        central = QWidget()
        central.setLayout(root)
        self.setCentralWidget(central)

        box = QVBoxLayout(self.controls_box)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self._position_group(), 1)
        box.addWidget(self._image_group())

        self.send_timer = QTimer(self, singleShot=True, interval=SEND_DELAY_MS)
        self.send_timer.timeout.connect(self._send_pending)
        client.available.connect(self._on_available)
        client.changed.connect(self._on_changed)
        client.controls_changed.connect(self._on_controls_changed)
        if hasattr(client, 'failed'):
            client.failed.connect(lambda msg: self.status.setText(f'Error: {msg}'))
        # The client may have connected before these signals were wired.
        self._on_available(getattr(client, 'is_available', False))
        if getattr(client, 'motor', None):
            self._on_changed(dict(client.motor))
        self.resize(720, 640)

    # Layout

    def _position_group(self):
        group = QGroupBox('Position')
        self.pad = PositionPad()
        self.pad.target_chosen.connect(self.client.goto)
        self.pad.nudged.connect(self.nudge)

        arrows = QGridLayout()
        for (row, col), (arrow, dx, dy, tip) in {
                (0, 1): (Qt.ArrowType.UpArrow, 0, 1, 'Tilt up'),
                (1, 0): (Qt.ArrowType.LeftArrow, -1, 0, 'Pan left'),
                (1, 2): (Qt.ArrowType.RightArrow, 1, 0, 'Pan right'),
                (2, 1): (Qt.ArrowType.DownArrow, 0, -1, 'Tilt down')}.items():
            b = QToolButton(arrowType=arrow, toolTip=tip, autoRepeat=True)
            b.setAutoRepeatInterval(150)
            b.clicked.connect(lambda _=False, dx=dx, dy=dy: self.nudge(dx, dy))
            arrows.addWidget(b, row, col)
        home = QToolButton(text='●', toolTip='Center')
        home.clicked.connect(self.client.center)
        arrows.addWidget(home, 1, 1)
        self.step = QComboBox(toolTip='Step for arrows and arrow keys')
        self.step.addItems(STEPS)
        self.step.setCurrentText('5°')
        side = QVBoxLayout()
        side.addLayout(arrows)
        side.addWidget(self.step)
        side.addStretch(1)

        top = QHBoxLayout()
        top.addWidget(self.pad, 1)
        top.addLayout(side)

        self.position_label = QLabel()
        center = QPushButton('Center')
        center.clicked.connect(self.client.center)
        calibrate = QPushButton('Calibrate')
        calibrate.setToolTip('Find the limit switches again, then center')
        calibrate.clicked.connect(self.client.calibrate)
        self.led = QCheckBox('LED')
        self.led.toggled.connect(self.client.set_led)
        actions = QHBoxLayout()
        actions.addWidget(self.position_label)
        actions.addStretch(1)
        actions.addWidget(center)
        actions.addWidget(calibrate)
        actions.addWidget(self.led)

        self.preset_row = QHBoxLayout()
        self.preset_row.addWidget(QLabel('Presets:'))
        self.preset_row.addStretch(1)
        save = QPushButton('Save current…')
        save.clicked.connect(self._ask_preset_name)
        self.preset_row.addWidget(save)
        for name, _, _ in self.presets:
            self._add_preset_button(name)

        layout = QVBoxLayout(group)
        layout.addLayout(top, 1)
        layout.addLayout(actions)
        layout.addLayout(self.preset_row)
        return group

    def _image_group(self):
        group = QGroupBox('Image')
        layout = QVBoxLayout(group)
        self.form = QFormLayout()
        layout.addLayout(self.form)
        reset = QPushButton('Reset to defaults')
        reset.clicked.connect(self.client.reset_controls)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(reset)
        layout.addLayout(row)
        return group

    def _build_sliders(self, described):
        while self.form.rowCount():
            self.form.removeRow(0)
        self.sliders.clear()
        self.value_labels.clear()
        for name, lo, hi, step, default, value in described:
            slider = QSlider(Qt.Orientation.Horizontal, minimum=lo, maximum=hi,
                             singleStep=step, pageStep=max(step, (hi - lo) // 20))
            slider.setValue(value)
            slider.setToolTip(f'{lo}..{hi}, default {default}. Double-click resets.')
            label = QLabel(str(value))
            label.setMinimumWidth(label.fontMetrics().horizontalAdvance('-0000'))
            label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            slider.valueChanged.connect(lambda v, n=name: self._slider_moved(n, v))
            slider.mouseDoubleClickEvent = lambda e, s=slider, d=default: s.setValue(d)
            row = QHBoxLayout()
            row.addWidget(slider, 1)
            row.addWidget(label)
            self.form.addRow(name.capitalize(), row)
            self.sliders[name] = slider
            self.value_labels[name] = label

    # Daemon state

    def _on_available(self, available):
        self.controls_box.setEnabled(available)
        if available:
            self._build_sliders(self.client.describe_controls())
            self._show_status()
            if self.show_preview.isChecked():
                self.preview.start()
        else:
            self.status.setText(NOT_CONNECTED)
            self.pad.set_moving(False)
            self.preview.stop()

    def _toggle_preview(self, on):
        self.preview.setVisible(on)
        if on:
            self.preview.start()
        else:
            self.preview.stop()

    def _on_changed(self, motor):
        self.motor = motor
        self.pad.set_target(motor['TargetPan'], motor['TargetTilt'])
        self.pad.set_moving(motor['State'] in ('moving', 'calibrating'))
        self.pad.set_position(motor['Pan'], motor['Tilt'])
        self.led.blockSignals(True)
        self.led.setChecked(motor['Led'])
        self.led.blockSignals(False)
        if motor['Calibrated']:
            self.position_label.setText(f'Pan {signed(motor["Pan"])}   '
                                        f'Tilt {signed(motor["Tilt"])}')
        else:
            self.position_label.setText('Position unknown')
        self._show_status()

    def _show_status(self):
        state = self.motor.get('State', 'idle')
        if state == 'error':
            text = f'Error: {self.motor.get("Error", "")}'
        elif state == 'disabled':
            text = 'Motor disabled after repeated timeouts. Replug the camera.'
        elif state in ('moving', 'calibrating'):
            text = f'Camera {state}…'
        else:
            text = 'Ready'
        self.status.setText(text)

    def _on_controls_changed(self, values):
        for name, value in values.items():
            slider = self.sliders.get(name)
            if slider is None or slider.isSliderDown() or name in self.pending:
                continue
            slider.blockSignals(True)
            slider.setValue(value)
            slider.blockSignals(False)
            self.value_labels[name].setText(str(value))

    # Actions

    def nudge(self, dx, dy):
        step = int(self.step.currentText().rstrip('°'))
        self.client.move(dx * step, dy * step)

    def _slider_moved(self, name, value):
        self.value_labels[name].setText(str(value))
        self.pending[name] = value
        if not self.send_timer.isActive():
            self.send_timer.start()

    def _send_pending(self):
        pending, self.pending = self.pending, {}
        for name, value in pending.items():
            self.client.set_control(name, value)

    # Presets

    def _load_presets(self):
        try:
            data = json.loads(self.settings.value('presets', '[]'))
            return [[str(n), int(p), int(t)] for n, p, t in data]
        except (TypeError, ValueError):
            return []

    def _store_presets(self):
        self.settings.setValue('presets', json.dumps(self.presets))
        self.settings.sync()

    def _ask_preset_name(self):
        name, ok = QInputDialog.getText(self, 'Save preset', 'Name for the current position:')
        if ok and name.strip():
            self.save_preset(name.strip())

    def save_preset(self, name):
        entry = [name, self.motor.get('Pan', 0), self.motor.get('Tilt', 0)]
        for i, (n, _, _) in enumerate(self.presets):
            if n == name:
                self.presets[i] = entry
                break
        else:
            self.presets.append(entry)
            self._add_preset_button(name)
        self._store_presets()

    def remove_preset(self, name):
        self.presets = [p for p in self.presets if p[0] != name]
        button = self.preset_buttons.pop(name, None)
        if button is not None:
            self.preset_row.removeWidget(button)
            button.deleteLater()
        self._store_presets()

    def _add_preset_button(self, name):
        b = QPushButton(name, toolTip='Right-click to remove')
        b.clicked.connect(lambda _=False, n=name: self._go_preset(n))
        b.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

        def menu(pos, n=name, b=b):
            m = QMenu(b)
            m.addAction('Remove', lambda: self.remove_preset(n))
            m.exec(b.mapToGlobal(pos))
        b.customContextMenuRequested.connect(menu)
        self.preset_row.insertWidget(self.preset_row.count() - 2, b)
        self.preset_buttons[name] = b

    def _go_preset(self, name):
        for n, pan, tilt in self.presets:
            if n == name:
                self.client.goto(pan, tilt)


def main(argv):
    app = QApplication(argv)
    app.setApplicationName('creative-live-motion')
    app.setApplicationDisplayName('Creative Live! Motion')
    app.setDesktopFileName('creative-live-motion')
    from .client import CameraClient
    win = MainWindow(CameraClient())
    win.show()
    return app.exec()


if __name__ == '__main__':
    sys.exit(main(sys.argv))
