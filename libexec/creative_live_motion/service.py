"""D-Bus interface of the daemon, on the session bus.

All methods return at once. Motor progress arrives as PropertiesChanged.
"""

import logging
import os
import threading
import time

import gi
gi.require_version('Gio', '2.0')
from gi.repository import Gio, GLib  # noqa: E402

from . import controls, settings, v4l2  # noqa: E402

log = logging.getLogger(__name__)

BUS_NAME = 'io.github.CreativeLiveMotion'
OBJECT_PATH = '/io/github/CreativeLiveMotion'
INTERFACE = 'io.github.CreativeLiveMotion.Camera1'

INTROSPECTION = f"""
<node>
  <interface name="{INTERFACE}">
    <method name="GoTo"><arg name="pan" type="i"/><arg name="tilt" type="i"/></method>
    <method name="Move"><arg name="dpan" type="i"/><arg name="dtilt" type="i"/></method>
    <method name="Center"/>
    <method name="Calibrate"/>
    <method name="SetLed"><arg name="on" type="b"/></method>
    <method name="DescribeControls">
      <arg name="controls" type="a(siiiii)" direction="out"/>
    </method>
    <method name="SetControl">
      <arg name="name" type="s"/><arg name="value" type="i"/>
      <arg name="applied" type="i" direction="out"/>
    </method>
    <method name="ResetControls"/>
    <property name="Pan" type="i" access="read"/>
    <property name="Tilt" type="i" access="read"/>
    <property name="TargetPan" type="i" access="read"/>
    <property name="TargetTilt" type="i" access="read"/>
    <property name="State" type="s" access="read"/>
    <property name="Calibrated" type="b" access="read"/>
    <property name="Led" type="b" access="read"/>
    <property name="Error" type="s" access="read"/>
    <property name="Controls" type="a{{si}}" access="read"/>
  </interface>
</node>
"""

# worker snapshot key -> (D-Bus property, signature)
MOTOR_PROPERTIES = {
    'pan': ('Pan', 'i'), 'tilt': ('Tilt', 'i'),
    'target_pan': ('TargetPan', 'i'), 'target_tilt': ('TargetTilt', 'i'),
    'state': ('State', 's'), 'calibrated': ('Calibrated', 'b'),
    'led': ('Led', 'b'), 'error': ('Error', 's'),
}


MOTOR_METHODS = {'GoTo', 'Move', 'Center', 'Calibrate', 'SetLed'}


class ServiceError(Exception):
    pass


def wait_for_loopback(video_node, timeout=15, run_root='/run'):
    """Return the loopback node that the system service allocated for video_node."""
    path = os.path.join(run_root, 'creative-live-motion-' + os.path.basename(video_node),
                        'loopback')
    end = time.monotonic() + timeout
    while True:
        try:
            with open(path) as f:
                fields = f.read().split()
            if fields:
                return fields[0]
        except OSError:
            pass
        if time.monotonic() >= end:
            raise ServiceError(f'{path} did not appear within {timeout} s; is the system '
                               'service creative-live-motion@.service installed and current?')
        time.sleep(0.1)


class GatedWriter:
    """Write V4L2 controls only while the gate is free.

    sq930x sends exposure and gain to the sensor over the bridge's internal
    bus, which the motor's EEPROM read and the stream start also use. Instead
    of blocking the main loop for a calibration, keep the latest value per
    control and retry.
    """

    RETRY_MS = 100

    def __init__(self, gate, write, context):
        self.gate = gate
        self.write = write
        self.context = context
        self.pending = {}
        self.retrying = False

    def set(self, cid, value):
        self.pending[cid] = value
        if not self._flush():
            self._schedule()

    def _flush(self):
        if not self.gate.acquire(blocking=False):
            return False
        try:
            while self.pending:
                self.write(*self.pending.popitem())
        finally:
            self.gate.release()
        return True

    def _schedule(self):
        if self.retrying:
            return
        self.retrying = True
        source = GLib.timeout_source_new(self.RETRY_MS)
        source.set_callback(self._retry)
        source.attach(self.context)

    def _retry(self, *args):
        try:
            done = self._flush()
        except OSError as e:
            log.error('cannot set image control: %s', e)
            done = not self.pending
        self.retrying = not done
        return self.retrying


class CameraService:
    def __init__(self, conn, worker, pipeline, video_fd, settings_path, gate=None):
        self.conn = conn
        self.context = GLib.MainContext.ref_thread_default()
        self.hardware = GatedWriter(gate or threading.Lock(),
                                    lambda cid, value: v4l2.set(video_fd, cid, value),
                                    self.context)
        self.worker = worker
        self.pipeline = pipeline
        self.video_fd = video_fd
        self.settings_path = settings_path
        self.settings = settings.load(settings_path)
        self.controls = list(controls.SOFTWARE) + self._hardware_controls()
        self.by_name = controls.by_name(self.controls)
        self.values = {}
        saved = self.settings['controls']
        for c in self.controls:
            if c.name in saved:
                self._apply(c, controls.clamp(c, saved[c.name]))
            elif c.kind == 'software':
                self._apply(c, c.default)
            else:
                self.values[c.name] = v4l2.get(video_fd, c.cid)
        self.motor = worker.snapshot()
        # Callbacks run in the context this service was created in.
        worker.on_change = self._schedule_motor_changed
        node = Gio.DBusNodeInfo.new_for_xml(INTROSPECTION)
        self.reg_id = conn.register_object(OBJECT_PATH, node.interfaces[0],
                                           self._on_call, self._on_get, None)

    def unregister(self):
        self.conn.unregister_object(self.reg_id)

    def _hardware_controls(self):
        if self.video_fd is None:
            return []
        result = []
        for name, cid in controls.HARDWARE.items():
            try:
                result.append(controls.hardware(name, *v4l2.query(self.video_fd, cid)))
            except OSError as e:
                log.warning('control %s unavailable: %s', name, e)
        return result

    def _apply(self, ctrl, value):
        if ctrl.kind == 'software':
            self.pipeline.set_software(ctrl, value)
        else:
            self.hardware.set(ctrl.cid, value)
        self.values[ctrl.name] = value

    def _save(self):
        try:
            settings.save(self.settings_path, self.settings)
        except OSError as e:
            log.error('cannot save settings: %s', e)

    def _emit(self, changed):
        self.conn.emit_signal(None, OBJECT_PATH, 'org.freedesktop.DBus.Properties',
                              'PropertiesChanged',
                              GLib.Variant('(sa{sv}as)', (INTERFACE, changed, [])))

    def _controls_variant(self):
        return GLib.Variant('a{si}', self.values)

    def _schedule_motor_changed(self, snap):
        source = GLib.idle_source_new()
        source.set_callback(self._motor_changed, snap)
        source.attach(self.context)

    def _motor_changed(self, snap):
        changed = {MOTOR_PROPERTIES[k][0]: GLib.Variant(MOTOR_PROPERTIES[k][1], v)
                   for k, v in snap.items() if self.motor.get(k) != v}
        self.motor = snap
        if changed:
            self._emit(changed)
        return False

    def _on_get(self, conn, sender, path, iface, prop):
        if prop == 'Controls':
            return self._controls_variant()
        for key, (name, sig) in MOTOR_PROPERTIES.items():
            if name == prop:
                return GLib.Variant(sig, self.motor[key])
        return None

    def _on_call(self, conn, sender, path, iface, method, params, invocation):
        args = params.unpack()
        try:
            result = getattr(self, '_m_' + method)(*args)
        except ServiceError as e:
            invocation.return_dbus_error(INTERFACE + '.Error', str(e))
            return
        except OSError as e:
            invocation.return_dbus_error(INTERFACE + '.Error', f'{method}: {e}')
            return
        if method in MOTOR_METHODS:
            # Targets change at once; make the next Get see them.
            self._motor_changed(self.worker.snapshot())
        invocation.return_value(result)

    def _m_GoTo(self, pan, tilt):
        self.worker.goto(pan, tilt)

    def _m_Move(self, dpan, dtilt):
        self.worker.move(dpan, dtilt)

    def _m_Center(self):
        self.worker.goto(0, 0)

    def _m_Calibrate(self):
        self.worker.calibrate()

    def _m_SetLed(self, on):
        self.worker.set_led(on)
        self.settings['led'] = on
        self._save()

    def _m_DescribeControls(self):
        return GLib.Variant('(a(siiiii))', ([
            (c.name, c.min, c.max, c.step, c.default, self.values[c.name])
            for c in self.controls],))

    def _m_SetControl(self, name, value):
        ctrl = self.by_name.get(name)
        if ctrl is None:
            raise ServiceError(f'unknown control {name!r}; known: {", ".join(self.by_name)}')
        value = controls.clamp(ctrl, value)
        self._apply(ctrl, value)
        self.settings['controls'][name] = value
        self._save()
        self._emit({'Controls': self._controls_variant()})
        return GLib.Variant('(i)', (value,))

    def _m_ResetControls(self):
        for c in self.controls:
            self._apply(c, c.default)
        self.settings['controls'] = {}
        self._save()
        self._emit({'Controls': self._controls_variant()})
