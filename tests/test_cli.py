import io
import threading
import unittest

from creative_live_motion import cli
from tests.dbus_harness import ServiceFixture, skip_without_bus


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(argv, out=out, err=err)
    return code, out.getvalue(), err.getvalue()


@skip_without_bus
class CliTest(unittest.TestCase):
    def setUp(self):
        self.f = ServiceFixture()

    def tearDown(self):
        self.f.close()

    def test_status_output(self):
        self.f.worker.change(pan=12, tilt=-3, target_pan=20, target_tilt=-3, led=False)
        code, out, _ = run(['status'])
        self.assertEqual(code, 0)
        self.assertIn('position: 12 -3\n', out)
        self.assertIn('target: 20 -3\n', out)
        self.assertIn('state: idle\n', out)
        self.assertIn('led: off\n', out)

    def test_status_uncalibrated(self):
        self.f.worker.change(calibrated=False)
        self.assertIn('position: unknown\n', run(['status'])[1])

    def test_commands_reach_worker(self):
        for argv in (['goto', '10', '-5'], ['pan', '-4'], ['tilt', '2'], ['center'],
                     ['calibrate'], ['led', 'off']):
            self.assertEqual(run(argv)[0], 0, argv)
        self.assertEqual(self.f.worker.calls, [
            ('goto', 10, -5), ('move', -4, 0), ('move', 0, 2), ('goto', 0, 0),
            ('calibrate',), ('led', False)])

    def test_set_and_controls(self):
        code, out, _ = run(['set', 'contrast', '999'])
        self.assertEqual((code, out), (0, 'contrast: 200\n'))
        out = run(['controls'])[1]
        self.assertIn('contrast 200 (0..200, default 100)\n', out)

    def test_bad_arguments(self):
        for argv in (['goto', '1'], ['pan', 'x'], ['led', 'maybe'], ['fly']):
            self.assertEqual(run(argv)[0], 2, argv)

    def test_set_unknown_control(self):
        code, _, err = run(['set', 'sharpness', '3'])
        self.assertEqual(code, 1)
        self.assertIn('unknown control', err)

    def test_wait_returns_when_target_reached(self):
        self.f.worker.change(state='moving', target_pan=30)
        timer = threading.Timer(0.5, lambda: self.f.worker.change(state='idle', pan=30))
        timer.start()
        code = run(['goto', '30', '0', '--wait'])[0]
        timer.join()
        self.assertEqual(code, 0)
        self.assertEqual(self.f.get('Pan'), 30)

    def test_wait_reports_error(self):
        timer = threading.Timer(0.3, lambda: self.f.worker.change(
            state='error', target_pan=10, error='USB request failed'))
        timer.start()
        code, _, err = run(['goto', '10', '0', '--wait'])
        timer.join()
        self.assertEqual(code, 1)
        self.assertIn('USB request failed', err)


@skip_without_bus
class NoDaemonTest(unittest.TestCase):
    def test_daemon_missing_message(self):
        code, _, err = run(['status'])
        self.assertEqual(code, 1)
        self.assertIn('daemon not running', err)


if __name__ == '__main__':
    unittest.main()
