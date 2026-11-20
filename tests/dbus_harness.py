"""Run a CameraService with fake parts on the session bus (use dbus-run-session)."""

import os
import tempfile
import threading
import unittest

import gi
gi.require_version('Gio', '2.0')
from gi.repository import Gio, GLib  # noqa: E402

from creative_live_motion import service  # noqa: E402

HAVE_BUS = bool(os.environ.get('DBUS_SESSION_BUS_ADDRESS'))
skip_without_bus = unittest.skipUnless(HAVE_BUS, 'needs dbus-run-session')


class FakeWorker:
    def __init__(self):
        self.calls = []
        self.on_change = lambda snap: None
        self.snap = {'pan': 0, 'tilt': 0, 'target_pan': 0, 'target_tilt': 0,
                     'state': 'idle', 'calibrated': True, 'led': True, 'error': ''}

    def snapshot(self):
        return dict(self.snap)

    def goto(self, pan, tilt):
        self.calls.append(('goto', pan, tilt))
        self.snap.update(target_pan=pan, target_tilt=tilt)

    def move(self, dpan, dtilt):
        self.calls.append(('move', dpan, dtilt))
        self.snap['target_pan'] += dpan
        self.snap['target_tilt'] += dtilt

    def calibrate(self):
        self.calls.append(('calibrate',))

    def set_led(self, on):
        self.calls.append(('led', on))

    def change(self, **kw):
        self.snap.update(kw)
        self.on_change(self.snapshot())


class FakePipeline:
    def __init__(self):
        self.values = {}

    def set_software(self, ctrl, value):
        self.values[ctrl.name] = value


class ServiceFixture:
    """Owns the service's bus name and runs it on a private main context in a thread.

    Not the default context: Qt (the GUI tests) owns that one.
    """

    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings_path = os.path.join(self.tmp.name, 'settings.json')
        self.worker = FakeWorker()
        self.pipeline = FakePipeline()
        self.context = GLib.MainContext()
        self.loop = GLib.MainLoop(self.context)
        owned = threading.Event()
        self.thread = threading.Thread(target=self._run, args=(owned,), daemon=True)
        self.thread.start()
        if not owned.wait(5):
            self.close()
            raise AssertionError('bus name not acquired')
        self.client = connect()

    def _run(self, owned):
        self.context.push_thread_default()
        conn = connect()
        svc = service.CameraService(conn, self.worker, self.pipeline, None, self.settings_path)
        owner = Gio.bus_own_name_on_connection(conn, service.BUS_NAME,
                                               Gio.BusNameOwnerFlags.NONE,
                                               lambda *a: owned.set(), None)
        try:
            self.loop.run()
        finally:
            Gio.bus_unown_name(owner)
            svc.unregister()
            conn.close_sync(None)
            self.context.pop_thread_default()

    def call(self, method, args=None, reply='()'):
        result = self.client.call_sync(
            service.BUS_NAME, service.OBJECT_PATH, service.INTERFACE, method, args,
            GLib.VariantType(reply), Gio.DBusCallFlags.NONE, 2000, None)
        return result.unpack()

    def get(self, prop):
        return self.client.call_sync(
            service.BUS_NAME, service.OBJECT_PATH, 'org.freedesktop.DBus.Properties', 'Get',
            GLib.Variant('(ss)', (service.INTERFACE, prop)), GLib.VariantType('(v)'),
            Gio.DBusCallFlags.NONE, 2000, None).unpack()[0]

    def close(self):
        self.loop.quit()
        self.context.wakeup()
        self.thread.join()
        if hasattr(self, 'client'):
            self.client.close_sync(None)
        self.tmp.cleanup()


def connect():
    """A private session-bus connection, independent of the shared singleton."""
    return Gio.DBusConnection.new_for_address_sync(
        os.environ['DBUS_SESSION_BUS_ADDRESS'],
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
        | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)


if __name__ == '__main__':
    # A fake daemon for out-of-process clients (the GUI tests).
    fixture = ServiceFixture()
    print('ready', flush=True)
    fixture.thread.join()
