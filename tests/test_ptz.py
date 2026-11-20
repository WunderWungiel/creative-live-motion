import os
import random
import tempfile
import unittest

from creative_live_motion import ptz
from tests.fake_camera import FakeCamera, FakeClock


def make(pan=0, tilt=0, calibrated=False):
    clock = FakeClock()
    cam = FakeCamera(pan, tilt, clock=clock)
    state = ptz.PtzState(calibrated=calibrated, pan=pan, tilt=tilt)
    return cam, state, ptz.Motor(cam, state, sleep=clock.sleep, clock=clock.clock)


class MotorTest(unittest.TestCase):
    def test_calibrate_sequence(self):
        cam, state, motor = make(pan=10, tilt=0)
        motor.calibrate()
        self.assertTrue(state.calibrated)
        self.assertEqual((state.pan, state.tilt), (0, 0))
        self.assertEqual(cam.degrees, (0, 0))
        self.assertEqual(cam.log, [('seek', 'pan'), ('seek', 'tilt'),
                                   ('move', 'pan', 0, 140), ('move', 'tilt', 0, 60)])

    def test_calibrate_leaves_pressed_switches_first(self):
        cam, state, motor = make(pan=-70, tilt=30)
        motor.calibrate()
        self.assertEqual(cam.log[0], ('move', 'pan', 0, 60))
        self.assertEqual((state.pan, state.tilt), (0, 0))

    def test_goto_clamps(self):
        cam, state, motor = make(calibrated=True)
        motor.goto(100, -50)
        self.assertEqual((state.pan, state.tilt), (70, -30))
        self.assertEqual(cam.degrees, (70, -30))

    def test_poll_interval(self):
        cam, state, motor = make(calibrated=True)
        motor.goto(20, 10)
        gaps = [b - a for a, b in zip(cam.poll_times, cam.poll_times[1:])]
        self.assertTrue(gaps)
        self.assertGreaterEqual(min(gaps), ptz.POLL_INTERVAL - 1e-9)

    def test_no_switch_read_while_moving(self):
        cam, state, motor = make(pan=5, tilt=-5)
        motor.calibrate()
        rng = random.Random(1)
        for _ in range(20):
            p, t = rng.randint(-90, 90), rng.randint(-40, 40)
            motor.goto(p, t)
            want = (max(-70, min(70, p)), max(-30, min(30, t)))
            self.assertEqual((state.pan, state.tilt), want)
            self.assertEqual(cam.degrees, want)


class SysfsTest(unittest.TestCase):
    def test_usb_node_for_video(self):
        with tempfile.TemporaryDirectory() as root:
            usb = os.path.join(root, 'devices/pci0000:00/usb2/2-4')
            iface = os.path.join(usb, '2-4:1.0')
            os.makedirs(os.path.join(iface, 'video4linux/video1'))
            for name, value in (('busnum', '2\n'), ('devnum', '17\n')):
                with open(os.path.join(usb, name), 'w') as f:
                    f.write(value)
            os.makedirs(os.path.join(root, 'class/video4linux'))
            os.symlink(os.path.join(iface, 'video4linux/video1'),
                       os.path.join(root, 'class/video4linux/video1'))
            os.symlink(iface, os.path.join(iface, 'video4linux/video1/device'))
            self.assertEqual(ptz.usb_node_for_video('/dev/video1', sysfs_root=root),
                             '/dev/bus/usb/002/017')

    def test_usb_node_for_missing_video(self):
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(ptz.PtzError):
                ptz.usb_node_for_video('/dev/video7', sysfs_root=root)


if __name__ == '__main__':
    unittest.main()
