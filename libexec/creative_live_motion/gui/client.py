"""Qt client of the daemon's D-Bus interface."""

from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot
from PyQt6.QtDBus import (QDBusConnection, QDBusInterface, QDBusMessage,
                          QDBusServiceWatcher)

BUS_NAME = 'io.github.CreativeLiveMotion'
OBJECT_PATH = '/io/github/CreativeLiveMotion'
INTERFACE = 'io.github.CreativeLiveMotion.Camera1'
PROPERTIES = 'org.freedesktop.DBus.Properties'


class CameraClient(QObject):
    available = pyqtSignal(bool)
    changed = pyqtSignal(dict)            # motor properties, all of them
    controls_changed = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self, bus=None, parent=None):
        super().__init__(parent)
        self.bus = bus or QDBusConnection.sessionBus()
        self.is_available = False
        self.motor = {}
        self.iface = QDBusInterface(BUS_NAME, OBJECT_PATH, INTERFACE, self.bus, self)
        self.props = QDBusInterface(BUS_NAME, OBJECT_PATH, PROPERTIES, self.bus, self)
        self.watcher = QDBusServiceWatcher(
            BUS_NAME, self.bus,
            QDBusServiceWatcher.WatchModeFlag.WatchForRegistration
            | QDBusServiceWatcher.WatchModeFlag.WatchForUnregistration, self)
        self.watcher.serviceRegistered.connect(self._registered)
        self.watcher.serviceUnregistered.connect(self._unregistered)
        self.bus.connect(BUS_NAME, OBJECT_PATH, PROPERTIES, 'PropertiesChanged',
                         self._properties_changed)
        if self.bus.interface().isServiceRegistered(BUS_NAME).value():
            self._registered(BUS_NAME)

    def _registered(self, name):
        reply = self.props.call('GetAll', INTERFACE)
        if reply.type() != QDBusMessage.MessageType.ReplyMessage:
            return
        values = dict(reply.arguments()[0])
        controls = values.pop('Controls', {})
        self.motor = values
        self.is_available = True
        self.available.emit(True)
        self.changed.emit(dict(self.motor))
        self.controls_changed.emit(dict(controls))

    def _unregistered(self, name):
        self.is_available = False
        self.available.emit(False)

    @pyqtSlot(QDBusMessage)
    def _properties_changed(self, msg):
        iface, changed, _ = msg.arguments()
        if iface != INTERFACE:
            return
        changed = dict(changed)
        controls = changed.pop('Controls', None)
        if changed:
            self.motor.update(changed)
            self.changed.emit(dict(self.motor))
        if controls is not None:
            self.controls_changed.emit(dict(controls))

    def _call(self, method, *args):
        reply = self.iface.call(method, *args)
        if reply.type() == QDBusMessage.MessageType.ErrorMessage:
            self.failed.emit(reply.errorMessage())
            return None
        return reply.arguments()

    def goto(self, pan, tilt):
        self._call('GoTo', int(pan), int(tilt))

    def move(self, dpan, dtilt):
        self._call('Move', int(dpan), int(dtilt))

    def center(self):
        self._call('Center')

    def calibrate(self):
        self._call('Calibrate')

    def set_led(self, on):
        self._call('SetLed', bool(on))

    def describe_controls(self):
        result = self._call('DescribeControls')
        return [tuple(c) for c in result[0]] if result else []

    def set_control(self, name, value):
        result = self._call('SetControl', name, int(value))
        return result[0] if result else None

    def reset_controls(self):
        self._call('ResetControls')
