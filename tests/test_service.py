import json
import os
import tempfile
import threading
import time
import unittest

from gi.repository import Gio, GLib

from creative_live_motion import service
from tests.dbus_harness import ServiceFixture, skip_without_bus


@skip_without_bus
class ServiceTest(unittest.TestCase):
    def setUp(self):
        self.f = ServiceFixture()
        self.signals = []
        self.got_signal = threading.Event()

        def on_signal(conn, sender, path, iface, name, params):
            self.signals.append(params.unpack())
            self.got_signal.set()
        self.f.client.signal_subscribe(service.BUS_NAME, 'org.freedesktop.DBus.Properties',
                                       'PropertiesChanged', service.OBJECT_PATH, None,
                                       Gio.DBusSignalFlags.NONE, on_signal)
        self.ctx = GLib.MainContext.default()

    def tearDown(self):
        self.f.close()

    def wait_signal(self, key):
        # The subscription delivers on this thread's default context.
        end = time.monotonic() + 5
        while time.monotonic() < end:
            while self.ctx.iteration(False):
                pass
            if any(key in changed for _, changed, _ in self.signals):
                return
            time.sleep(0.02)
        self.fail(f'no PropertiesChanged with {key}: {self.signals}')

    def test_goto_calls_worker(self):
        self.f.call('GoTo', GLib.Variant('(ii)', (40, -10)))
        self.f.call('Move', GLib.Variant('(ii)', (5, 0)))
        self.f.call('Center')
        self.f.call('Calibrate')
        self.assertEqual(self.f.worker.calls, [('goto', 40, -10), ('move', 5, 0),
                                               ('goto', 0, 0), ('calibrate',)])

    def test_set_led_persists(self):
        self.f.call('SetLed', GLib.Variant('(b)', (False,)))
        self.assertEqual(self.f.worker.calls, [('led', False)])
        with open(self.f.settings_path) as fh:
            self.assertIs(json.load(fh)['led'], False)

    def test_set_control_clamps_and_persists(self):
        applied = self.f.call('SetControl', GLib.Variant('(si)', ('brightness', 500)), '(i)')
        self.assertEqual(applied, (100,))
        self.assertEqual(self.f.pipeline.values['brightness'], 100)
        with open(self.f.settings_path) as fh:
            self.assertEqual(json.load(fh)['controls']['brightness'], 100)
        self.wait_signal('Controls')
        self.assertEqual(self.f.get('Controls')['brightness'], 100)

    def test_describe_and_reset(self):
        self.f.call('SetControl', GLib.Variant('(si)', ('gamma', 200)), '(i)')
        described = self.f.call('DescribeControls', reply='(a(siiiii))')[0]
        by_name = {d[0]: d for d in described}
        self.assertEqual(by_name['gamma'], ('gamma', 10, 300, 1, 100, 200))
        self.assertNotIn('exposure', by_name)           # no video fd in tests
        self.f.call('ResetControls')
        self.assertEqual(self.f.pipeline.values['gamma'], 100)
        self.assertEqual(self.f.get('Controls')['gamma'], 100)

    def test_unknown_control_errors(self):
        with self.assertRaises(GLib.Error) as cm:
            self.f.call('SetControl', GLib.Variant('(si)', ('sharpness', 1)), '(i)')
        self.assertIn('sharpness', cm.exception.message)

    def test_state_signal(self):
        self.f.worker.change(state='moving', target_pan=30)
        self.wait_signal('State')
        changed = [c for _, c, _ in self.signals if 'State' in c][0]
        self.assertEqual(changed['State'], 'moving')
        self.assertEqual(changed['TargetPan'], 30)
        self.assertEqual(self.f.get('State'), 'moving')

    def test_saved_settings_applied(self):
        self.f.close()
        tmp = tempfile.mkdtemp()
        path = os.path.join(tmp, 'settings.json')
        with open(path, 'w') as fh:
            json.dump({'controls': {'saturation': 150, 'nonsense': 3}, 'led': True}, fh)
        from tests.dbus_harness import FakePipeline, FakeWorker
        pipe = FakePipeline()
        conn = Gio.bus_get_sync(Gio.BusType.SESSION)
        svc = service.CameraService(conn, FakeWorker(), pipe, None, path)
        try:
            self.assertEqual(pipe.values['saturation'], 150)
            self.assertEqual(pipe.values['brightness'], 0)
        finally:
            svc.unregister()
        self.f = ServiceFixture()


class LoopbackTest(unittest.TestCase):
    def test_missing_loopback_times_out(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(service.ServiceError) as cm:
                service.wait_for_loopback('/dev/video9', timeout=0.2, run_root=tmp)
            self.assertIn(os.path.join(tmp, 'creative-live-motion-video9', 'loopback'),
                          str(cm.exception))

    def test_loopback_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'creative-live-motion-video1'))
            with open(os.path.join(tmp, 'creative-live-motion-video1', 'loopback'), 'w') as fh:
                fh.write('/dev/video2 1234\n')
            self.assertEqual(service.wait_for_loopback('/dev/video1', run_root=tmp),
                             '/dev/video2')


if __name__ == '__main__':
    unittest.main()
