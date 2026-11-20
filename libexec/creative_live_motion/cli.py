"""creative-live-motion-ptz: command-line client of the daemon."""

import sys
import time

import gi
gi.require_version('Gio', '2.0')
from gi.repository import Gio, GLib  # noqa: E402

from . import service  # noqa: E402

USAGE = """\
usage: creative-live-motion-ptz COMMAND [--wait]
  status            show position, state and LED
  calibrate         find the limit switches and centre
  center            move to 0 0
  goto PAN TILT     absolute position in degrees (pan -70..70, tilt -30..30)
  pan DEG           relative pan
  tilt DEG          relative tilt
  led on|off        camera LED
  controls          list image controls
  set NAME VALUE    change an image control
  wait              wait until the motor is idle
Movement commands return at once; --wait waits for the motor."""

ARITY = {'status': 0, 'calibrate': 0, 'center': 0, 'goto': 2, 'pan': 1, 'tilt': 1,
         'led': 1, 'controls': 0, 'set': 2, 'wait': 0}
BUSY = ('moving', 'calibrating')
WAIT_TIMEOUT = 60
IDLE_GRACE = 2.0


class UsageError(Exception):
    pass


class Client:
    def __init__(self):
        self.conn = Gio.bus_get_sync(Gio.BusType.SESSION)

    def call(self, method, sig=None, args=(), reply='()'):
        params = GLib.Variant(sig, args) if sig else None
        return self.conn.call_sync(service.BUS_NAME, service.OBJECT_PATH, service.INTERFACE,
                                   method, params, GLib.VariantType(reply),
                                   Gio.DBusCallFlags.NO_AUTO_START, 5000, None).unpack()

    def props(self):
        return self.conn.call_sync(service.BUS_NAME, service.OBJECT_PATH,
                                   'org.freedesktop.DBus.Properties', 'GetAll',
                                   GLib.Variant('(s)', (service.INTERFACE,)),
                                   GLib.VariantType('(a{sv})'), Gio.DBusCallFlags.NONE,
                                   5000, None).unpack()[0]

    def wait(self, expect_busy=False):
        """Wait for the motor to settle. Returns the error text, or ''."""
        start = time.monotonic()
        idle_since = None
        saw_busy = False
        while time.monotonic() - start < WAIT_TIMEOUT:
            p = self.props()
            if p['State'] in ('error', 'disabled'):
                return p['Error'] or f'motor {p["State"]}'
            if p['State'] in BUSY:
                saw_busy, idle_since = True, None
            else:
                reached = (p['Pan'], p['Tilt']) == (p['TargetPan'], p['TargetTilt'])
                if saw_busy or (reached and not expect_busy):
                    return ''
                idle_since = idle_since or time.monotonic()
                if time.monotonic() - idle_since > IDLE_GRACE:
                    return ''
            time.sleep(0.1)
        return 'timed out waiting for the motor'


def parse_int(text):
    try:
        return int(text)
    except ValueError:
        raise UsageError(f'not a whole number: {text}') from None


def run(argv, out):
    wait = '--wait' in argv
    argv = [a for a in argv if a != '--wait']
    if not argv or argv[0] in ('-h', '--help', 'help'):
        out.write(USAGE + '\n')
        return 0 if argv else 2
    cmd, args = argv[0], argv[1:]
    if ARITY.get(cmd) != len(args):
        raise UsageError(USAGE)
    c = Client()
    if cmd == 'status':
        p = c.props()
        pos = f'{p["Pan"]} {p["Tilt"]}' if p['Calibrated'] else 'unknown'
        out.write(f'position: {pos}\ntarget: {p["TargetPan"]} {p["TargetTilt"]}\n'
                  f'state: {p["State"]}\nled: {"on" if p["Led"] else "off"}\n')
        if p['Error']:
            out.write(f'error: {p["Error"]}\n')
        return 0
    if cmd == 'controls':
        for name, lo, hi, _, default, value in c.call('DescribeControls',
                                                      reply='(a(siiiii))')[0]:
            out.write(f'{name} {value} ({lo}..{hi}, default {default})\n')
        return 0
    if cmd == 'set':
        applied = c.call('SetControl', '(si)', (args[0], parse_int(args[1])), '(i)')[0]
        out.write(f'{args[0]}: {applied}\n')
        return 0
    if cmd == 'led':
        if args[0] not in ('on', 'off'):
            raise UsageError(USAGE)
        c.call('SetLed', '(b)', (args[0] == 'on',))
        return 0
    if cmd == 'goto':
        c.call('GoTo', '(ii)', tuple(parse_int(a) for a in args))
    elif cmd == 'pan':
        c.call('Move', '(ii)', (parse_int(args[0]), 0))
    elif cmd == 'tilt':
        c.call('Move', '(ii)', (0, parse_int(args[0])))
    elif cmd == 'center':
        c.call('Center')
    elif cmd == 'calibrate':
        c.call('Calibrate')
    if wait or cmd == 'wait':
        error = c.wait(expect_busy=cmd == 'calibrate')
        if error:
            raise service.ServiceError(error)
    return 0


def main(argv, out=sys.stdout, err=sys.stderr):
    try:
        return run(argv, out)
    except UsageError as e:
        err.write(f'{e}\n')
        return 2
    except service.ServiceError as e:
        err.write(f'creative-live-motion-ptz: {e}\n')
        return 1
    except GLib.Error as e:
        if Gio.DBusError.is_remote_error(e):
            name = Gio.DBusError.get_remote_error(e)
            if name in ('org.freedesktop.DBus.Error.ServiceUnknown',
                        'org.freedesktop.DBus.Error.NameHasNoOwner'):
                err.write('creative-live-motion-ptz: daemon not running '
                          '(is the camera plugged in? see systemctl --user status '
                          "'creative-live-motion@*')\n")
                return 1
            Gio.DBusError.strip_remote_error(e)
        err.write(f'creative-live-motion-ptz: {e.message}\n')
        return 1
