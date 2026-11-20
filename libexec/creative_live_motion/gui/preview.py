"""Optional live preview of the converted stream (the loopback node).

v4l2loopback serves several readers, so this works while another app uses
the camera.
"""

from PyQt6.QtCore import Qt
from PyQt6.QtMultimedia import QCamera, QMediaCaptureSession, QMediaDevices
from PyQt6.QtMultimediaWidgets import QVideoWidget
from PyQt6.QtWidgets import QLabel, QStackedLayout, QWidget

LOOPBACK_NAME = 'Creative Live! Motion'


def find_device(devices=None):
    """The loopback camera, once the daemon writes to it (it has formats then)."""
    for d in QMediaDevices.videoInputs() if devices is None else devices:
        if d.description() == LOOPBACK_NAME and d.videoFormats():
            return d
    return None


class Preview(QWidget):
    def __init__(self, parent=None, find=find_device):
        super().__init__(parent)
        self.find = find
        self.camera = None
        self.session = QMediaCaptureSession(self)
        self.video = QVideoWidget()
        self.video.setMinimumSize(320, 240)
        self.session.setVideoOutput(self.video)
        self.message = QLabel(alignment=Qt.AlignmentFlag.AlignCenter, wordWrap=True)
        self.message.setMinimumSize(320, 240)
        self.stack = QStackedLayout(self)
        self.stack.addWidget(self.video)
        self.stack.addWidget(self.message)

    @property
    def running(self):
        return self.camera is not None and self.camera.isActive()

    def start(self):
        self.stop()
        device = self.find()
        if device is None:
            self._show_message(f'Preview not available: no “{LOOPBACK_NAME}” camera yet.')
            return
        self.camera = QCamera(device)
        self.camera.errorOccurred.connect(
            lambda error, text: self._show_message(f'Preview failed: {text}'))
        self.session.setCamera(self.camera)
        self.stack.setCurrentWidget(self.video)
        self.camera.start()

    def stop(self):
        if self.camera is not None:
            self.camera.stop()
            self.session.setCamera(None)
            self.camera.deleteLater()
            self.camera = None

    def _show_message(self, text):
        self.stop()
        self.message.setText(text)
        self.stack.setCurrentWidget(self.message)
