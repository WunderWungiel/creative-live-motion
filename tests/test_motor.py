import threading
import time
import unittest

from creative_live_motion import motor, ptz
from tests.fake_camera import FakeCamera


def fast_sleep(seconds):
    time.sleep(0.001)


class WorkerTest(unittest.TestCase):
    def setUp(self):
        self.cam = FakeCamera(polls_per_move=10)
        self.state = ptz.PtzState(calibrated=True)
        self.changes = []
        self.gate = threading.Lock()
        self.worker = motor.MotorWorker(ptz.Motor(self.cam, self.state, sleep=fast_sleep),
                                        self.changes.append, gate=self.gate)
        self.worker.start()

    def tearDown(self):
        self.worker.stop()

    def wait_idle(self, timeout=5):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.worker.snapshot()['state'] in ('idle', 'error', 'disabled') \
                    and not self.worker.busy():
                return
            time.sleep(0.01)
        self.fail(f'worker not idle: {self.worker.snapshot()}')

    def test_coalesces_targets(self):
        for i in range(50):
            self.worker.goto(i, i % 30)
        self.wait_idle()
        moves = [c for c in self.cam.log if c[0] == 'move']
        self.assertLess(len(moves), 6)
        self.assertEqual(self.cam.degrees, (49, 19))
        snap = self.worker.snapshot()
        self.assertEqual((snap['pan'], snap['tilt']), (49, 19))
        self.assertEqual(snap['state'], 'idle')

    def test_move_accumulates(self):
        for _ in range(4):
            self.worker.move(5, 0)
        self.assertEqual(self.worker.snapshot()['target_pan'], 20)
        self.wait_idle()
        self.assertEqual(self.worker.snapshot()['pan'], 20)

    def test_calibrate_then_pending_goto(self):
        self.worker.calibrate()
        self.worker.goto(30, 10)
        self.wait_idle()
        self.assertEqual(self.cam.log[0], ('seek', 'pan'))
        self.assertEqual(self.cam.degrees, (30, 10))
        self.assertTrue(self.worker.snapshot()['calibrated'])

    def test_uncalibrated_goto_calibrates_first(self):
        self.state.calibrated = False
        self.worker.goto(10, 0)
        self.wait_idle()
        self.assertEqual(self.cam.log[0], ('seek', 'pan'))
        self.assertEqual(self.cam.degrees, (10, 0))

    def test_usb_error_sets_error_state(self):
        self.cam.fail_on_command = ptz.PtzError('USB request 0x011b failed: No such device')
        self.worker.goto(10, 0)
        self.wait_idle()
        snap = self.worker.snapshot()
        self.assertEqual(snap['state'], 'error')
        self.assertIn('No such device', snap['error'])
        self.assertFalse(snap['calibrated'])
        self.assertTrue(self.worker.alive())
        self.cam.fail_on_command = None
        self.worker.goto(10, 0)
        self.wait_idle()
        self.assertEqual(self.worker.snapshot()['state'], 'idle')
        self.assertEqual(self.cam.degrees, (10, 0))

    def test_failed_calibration_drops_pending_target(self):
        self.state.calibrated = False
        attempts = []

        def fail(*args, **kwargs):
            attempts.append(args)
            raise ptz.PtzError('no limit switch')
        self.cam.motor_command = fail
        self.worker.goto(10, 0)
        time.sleep(0.2)
        self.assertEqual(len(attempts), 1)              # no endless recalibration
        self.assertEqual(self.worker.snapshot()['state'], 'error')

    def test_led_stays_off_after_limit_and_calibration(self):
        self.worker.set_led(False)
        self.worker.goto(ptz.PAN_MIN, 0)                # the seek blinks the LED
        self.wait_idle()
        self.assertIs(self.cam.led, False)
        self.worker.calibrate()
        self.wait_idle()
        self.assertIs(self.cam.led, False)
        self.assertIs(self.worker.snapshot()['led'], False)

    def test_waits_for_gate(self):
        self.gate.acquire()                             # the stream is starting
        self.worker.goto(10, 0)
        time.sleep(0.2)
        self.assertEqual(self.cam.log, [])
        self.gate.release()
        self.wait_idle()
        self.assertEqual(self.cam.degrees, (10, 0))

    def test_holds_gate_while_moving(self):
        self.cam.polls_per_move = 100
        self.worker.goto(10, 0)
        time.sleep(0.1)
        self.assertFalse(self.gate.acquire(blocking=False))
        self.wait_idle()
        self.assertTrue(self.gate.acquire(blocking=False))
        self.gate.release()

    def test_targets_clamped(self):
        self.worker.goto(500, 500)
        snap = self.worker.snapshot()
        self.assertEqual((snap['target_pan'], snap['target_tilt']), (70, 30))

    def test_led(self):
        self.worker.set_led(False)
        self.wait_idle()
        self.assertIs(self.cam.led, False)
        self.assertIs(self.worker.snapshot()['led'], False)

    def test_changes_reported(self):
        self.worker.goto(5, 0)
        self.wait_idle()
        states = [c['state'] for c in self.changes]
        self.assertIn('moving', states)
        self.assertEqual(states[-1], 'idle')


if __name__ == '__main__':
    unittest.main()
