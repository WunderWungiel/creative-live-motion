"""A simulated camera for motor tests. Positions are motor steps (half degrees)."""

from creative_live_motion import ptz

PAN_SWITCH = ptz.PAN_MIN * 2
TILT_SWITCH = ptz.TILT_MAX * 2


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class FakeCamera:
    def __init__(self, pan=0, tilt=0, polls_per_move=3, clock=None):
        self.pan = pan * 2
        self.tilt = tilt * 2
        self.polls_per_move = polls_per_move
        self.remaining = 0
        self.log = []
        self.poll_times = []
        self.clock = clock
        self.led = None
        self.fail_on_command = None

    def set_speed(self, speed):
        assert speed == ptz.SPEED

    def motor_command(self, axis, seek, direction=0, steps=0):
        if self.fail_on_command:
            raise self.fail_on_command
        assert self.remaining == 0, 'command sent while moving'
        if seek:
            self.log.append(('seek', axis))
            if axis == ptz.PAN:
                self.pan = PAN_SWITCH
            else:
                self.tilt = TILT_SWITCH
        else:
            self.log.append(('move', axis, direction, steps))
            if axis == ptz.PAN:
                self.pan += -steps if direction == 1 else steps
                self.pan = max(self.pan, PAN_SWITCH)
            else:
                self.tilt += steps if direction == 1 else -steps
                self.tilt = min(self.tilt, TILT_SWITCH)
        self.remaining = self.polls_per_move

    def moving(self):
        if self.clock:
            self.poll_times.append(self.clock.clock())
        if self.remaining:
            self.remaining -= 1
            return (True, False)
        return (False, False)

    def stop(self):
        self.remaining = 0

    def at_switch(self, axis):
        assert self.remaining == 0, 'switch read while moving'
        if axis == ptz.PAN:
            return self.pan == PAN_SWITCH
        return self.tilt == TILT_SWITCH

    def set_led(self, on):
        self.led = on

    def blink_led(self):
        self.led = True

    def read_offsets(self):
        assert self.remaining == 0
        return [0, 0]

    @property
    def degrees(self):
        return (self.pan / 2, self.tilt / 2)
