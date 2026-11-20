"""creative-live-motion-daemon VIDEO_NODE: video conversion and motor control.

Started per camera by the systemd user unit creative-live-motion@.service.
"""

import logging
import os
import signal
import threading

import gi
gi.require_version('Gio', '2.0')
from gi.repository import Gio, GLib  # noqa: E402

from . import motor, pipeline, ptz, service, settings  # noqa: E402

log = logging.getLogger('creative-live-motion')


def main(argv):
    logging.basicConfig(level=logging.DEBUG if os.environ.get('CLM_DEBUG') else logging.INFO,
                        format='%(message)s')
    if len(argv) != 1:
        print('usage: creative-live-motion-daemon VIDEO_NODE')
        return 2
    video = argv[0]
    try:
        loopback = service.wait_for_loopback(video)
        usb = ptz.usb_node_for_video(video)
        cam = ptz.Camera(usb)
        video_fd = os.open(video, os.O_RDWR | os.O_CLOEXEC)
    except (service.ServiceError, ptz.PtzError, OSError) as e:
        log.error('%s', e)
        return 1
    log.info('camera %s (usb %s) -> %s', video, usb, loopback)

    gate = threading.Lock()                   # stream start vs. motor, see pipeline.py
    worker = motor.MotorWorker(ptz.Motor(cam, ptz.PtzState()), gate=gate)
    pipe = pipeline.Pipeline(video, loopback, gate=gate)
    conn = Gio.bus_get_sync(Gio.BusType.SESSION)
    svc = service.CameraService(conn, worker, pipe, video_fd, settings.default_path(),
                                gate=gate)
    loop = GLib.MainLoop()
    status = 0

    def acquired(conn, name):
        pipe.start()                          # takes the gate first
        worker.start()
        worker.calibrate()                    # as Windows does on plug-in, once streaming
        worker.set_led(svc.settings['led'])

    def lost(conn, name):
        nonlocal status
        log.error('cannot own %s: another daemon is running', name)
        status = 1
        loop.quit()

    def quit():
        loop.quit()
        return False

    Gio.bus_own_name_on_connection(conn, service.BUS_NAME, Gio.BusNameOwnerFlags.NONE,
                                   acquired, lost)
    for sig in (signal.SIGTERM, signal.SIGINT):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, quit)
    loop.run()
    pipe.stop()
    worker.stop()
    svc.unregister()
    return status
