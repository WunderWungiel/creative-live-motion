import os
import subprocess
import sys
import time
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt6.QtCore import QObject, QPointF, QRectF, QSettings, pyqtSignal  # noqa: E402
from PyQt6.QtWidgets import QApplication, QSlider  # noqa: E402

from creative_live_motion.gui import client, pad, preview, window  # noqa: E402
from tests.dbus_harness import HAVE_BUS  # noqa: E402

app = QApplication.instance() or QApplication([])
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CONTROLS = [('brightness', -100, 100, 1, 0, 0), ('gamma', 10, 300, 1, 100, 150),
            ('exposure', 1, 4095, 1, 854, 854)]
MOTOR = {'Pan': 0, 'Tilt': 0, 'TargetPan': 0, 'TargetTilt': 0, 'State': 'idle',
         'Calibrated': True, 'Led': True, 'Error': ''}


def process_events(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)


class FakeClient(QObject):
    available = pyqtSignal(bool)
    changed = pyqtSignal(dict)
    controls_changed = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.calls = []
        self.is_available = False
        self.motor = {}

    def describe_controls(self):
        return list(CONTROLS)

    def __getattr__(self, name):
        if name in ('goto', 'move', 'center', 'calibrate', 'set_led', 'set_control',
                    'reset_controls'):
            return lambda *a: self.calls.append((name,) + a)
        raise AttributeError(name)


class PadTest(unittest.TestCase):
    def test_pad_mapping(self):
        rect = QRectF(10, 20, 700, 300)
        self.assertEqual(pad.to_degrees(rect, QPointF(360, 170)), (0, 0))
        self.assertEqual(pad.to_degrees(rect, QPointF(10, 20)), (-70, 30))
        self.assertEqual(pad.to_degrees(rect, QPointF(710, 320)), (70, -30))
        self.assertEqual(pad.to_degrees(rect, QPointF(-500, 900)), (-70, -30))
        p = pad.to_point(rect, 35, -15)
        self.assertEqual((p.x(), p.y()), (535, 245))

    def test_pad_aspect(self):
        for w, h in ((400, 400), (1000, 200), (300, 129)):
            r = pad.pad_rect(QRectF(0, 0, w, h))
            self.assertAlmostEqual(r.width() / r.height(), 7 / 3)
            self.assertLessEqual(r.width(), w)
            self.assertLessEqual(r.height(), h)

    def test_estimate_moves_pan_then_tilt(self):
        p = pad.PositionPad()
        p.set_position(0, 0)
        p.set_target(10, 10)
        p.set_moving(True)
        p.advance(5 * pad.SECONDS_PER_DEGREE)
        self.assertAlmostEqual(p.estimate[0], 5)
        self.assertEqual(p.estimate[1], 0)
        p.advance(10 * pad.SECONDS_PER_DEGREE)
        self.assertEqual(p.estimate[0], 10)
        self.assertAlmostEqual(p.estimate[1], 5)
        p.set_moving(False)
        p.set_position(10, 10)
        self.assertEqual(p.estimate, [10, 10])

    def test_drag_emits_target(self):
        p = pad.PositionPad()
        p.resize(700, 300)
        got = []
        p.target_chosen.connect(lambda a, b: got.append((a, b)))
        r = p.area()
        p.choose(pad.to_point(r, 20, -10))
        p.choose(pad.to_point(r, 20, -10))          # unchanged: no second call
        self.assertEqual(got, [(20, -10)])


class WindowTest(unittest.TestCase):
    def setUp(self):
        QSettings('creative-live-motion-test', 'gui').clear()
        self.client = FakeClient()
        self.win = window.MainWindow(self.client, QSettings('creative-live-motion-test', 'gui'))

    def tearDown(self):
        self.win.close()
        QSettings('creative-live-motion-test', 'gui').clear()

    def test_window_tracks_service(self):
        self.client.available.emit(False)
        self.assertFalse(self.win.controls_box.isEnabled())
        self.assertIn('Camera not connected', self.win.status.text())
        self.client.available.emit(True)
        self.assertTrue(self.win.controls_box.isEnabled())
        self.client.available.emit(False)
        self.assertFalse(self.win.controls_box.isEnabled())

    def test_sliders_from_controls(self):
        self.client.available.emit(True)
        sliders = self.win.sliders
        self.assertEqual(sorted(sliders), ['brightness', 'exposure', 'gamma'])
        s = sliders['gamma']
        self.assertIsInstance(s, QSlider)
        self.assertEqual((s.minimum(), s.maximum(), s.value()), (10, 300, 150))
        self.client.available.emit(True)                # reconnect does not duplicate
        self.assertEqual(len(self.win.findChildren(QSlider)), 3)

    def test_slider_changes_coalesced(self):
        self.client.available.emit(True)
        for v in range(10, 60, 5):
            self.win.sliders['brightness'].setValue(v)
        process_events(0.2)
        sets = [c for c in self.client.calls if c[0] == 'set_control']
        self.assertEqual(sets, [('set_control', 'brightness', 55)])

    def test_controls_changed_updates_slider(self):
        self.client.available.emit(True)
        self.client.controls_changed.emit({'brightness': -30})
        self.assertEqual(self.win.sliders['brightness'].value(), -30)
        process_events(0.1)
        self.assertEqual([c for c in self.client.calls if c[0] == 'set_control'], [])

    def test_motor_state_shown(self):
        self.client.available.emit(True)
        self.client.changed.emit(dict(MOTOR, State='moving', TargetPan=40))
        self.assertIn('moving', self.win.status.text())
        self.assertEqual(self.win.pad.target, (40, 0))
        self.client.changed.emit(dict(MOTOR, State='error', Error='USB request failed'))
        self.assertIn('USB request failed', self.win.status.text())

    def test_nudge_uses_step(self):
        self.client.available.emit(True)
        self.win.step.setCurrentText('10°')
        self.win.nudge(-1, 0)
        self.assertEqual(self.client.calls[-1], ('move', -10, 0))

    def test_presets(self):
        self.client.available.emit(True)
        self.client.changed.emit(dict(MOTOR, Pan=25, Tilt=-5))
        self.win.save_preset('Desk')
        self.assertEqual(self.win.presets, [['Desk', 25, -5]])
        self.win.preset_buttons['Desk'].click()
        self.assertEqual(self.client.calls[-1], ('goto', 25, -5))
        again = window.MainWindow(FakeClient(), QSettings('creative-live-motion-test', 'gui'))
        self.assertEqual(again.presets, [['Desk', 25, -5]])
        again.close()
        self.win.remove_preset('Desk')
        self.assertEqual(self.win.presets, [])


class PreviewTest(unittest.TestCase):
    def test_find_matches_exact_name(self):
        class Dev:
            def __init__(self, name, formats):
                self.name, self.formats = name, formats

            def description(self):
                return self.name

            def videoFormats(self):
                return self.formats
        devices = [Dev('Creative EbCam Live! Motion', []), Dev('Creative Live! Motion', [1])]
        self.assertIs(preview.find_device(devices), devices[1])
        self.assertIsNone(preview.find_device(devices[:1]))

    def test_unavailable_shows_message(self):
        p = preview.Preview(find=lambda: None)
        p.start()
        self.assertFalse(p.running)
        self.assertIn('not available', p.message.text())
        p.stop()


class WindowPreviewTest(unittest.TestCase):
    def test_initial_state_from_running_daemon(self):
        c = FakeClient()
        c.is_available = True
        c.motor = dict(MOTOR, Pan=-20, Tilt=10, TargetPan=-20, TargetTilt=10, Led=False)
        settings = QSettings('creative-live-motion-test', 'gui')
        win = window.MainWindow(c, settings, preview_find=lambda: None)
        try:
            self.assertIn('-20', win.position_label.text())
            self.assertEqual(win.pad.position, (-20, 10))
            self.assertFalse(win.led.isChecked())
        finally:
            win.close()
            settings.clear()

    def test_preview_toggle(self):
        c = FakeClient()
        settings = QSettings('creative-live-motion-test', 'gui')
        settings.clear()
        win = window.MainWindow(c, settings, preview_find=lambda: None)
        try:
            self.assertFalse(win.preview.isVisibleTo(win))
            c.available.emit(True)
            win.show_preview.setChecked(True)
            self.assertTrue(win.preview.isVisibleTo(win))
            win.show_preview.setChecked(False)
            self.assertFalse(win.preview.isVisibleTo(win))
        finally:
            win.close()
            settings.clear()


@unittest.skipUnless(HAVE_BUS, 'needs dbus-run-session')
class ClientTest(unittest.TestCase):
    def test_client_against_service(self):
        c = client.CameraClient()
        seen = {'available': [], 'changed': []}
        c.available.connect(seen['available'].append)
        c.changed.connect(seen['changed'].append)
        proc = subprocess.Popen([sys.executable, '-m', 'tests.dbus_harness'], cwd=ROOT,
                                stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(proc.stdout.readline().strip(), 'ready')
            process_events(0.5)
            self.assertEqual(seen['available'][-1:], [True])
            self.assertTrue(c.is_available)
            self.assertEqual(seen['changed'][-1]['State'], 'idle')
            self.assertEqual([d[0] for d in c.describe_controls()][:2],
                             ['brightness', 'contrast'])
            c.goto(30, -10)
            process_events(0.5)
            self.assertEqual(seen['changed'][-1]['TargetPan'], 30)
            self.assertEqual(c.set_control('gamma', 999), 300)
        finally:
            proc.terminate()
            proc.wait()
            proc.stdout.close()
        process_events(0.5)
        self.assertEqual(seen['available'][-1], False)


if __name__ == '__main__':
    unittest.main()
