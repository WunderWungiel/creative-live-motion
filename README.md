# Creative Live! Motion on Linux

Makes the Creative WebCam Live! Motion (USB `041e:4041`) work as a normal webcam, with pan/tilt.

The kernel driver `sq930x` only delivers raw Bayer video, which browsers cannot use. This project converts it and offers it as a virtual camera named **Creative Live! Motion**. It also drives the pan/tilt motor, which the kernel driver does not support.

## Install

Packages on Arch Linux:

```sh
sudo pacman -S --needed v4l2loopback-dkms v4l2loopback-utils linux-headers python-gobject \
    python-pyqt6 qt6-multimedia gst-plugins-base gst-plugins-good gst-plugins-bad
```

DKMS needs the headers of the kernel you run. Then:

```sh
sudo make install
sudo systemctl daemon-reload
sudo udevadm control --reload
systemctl --user daemon-reload
```

Replug the camera. It turns to its limits and back to the centre, then video starts. `sudo make uninstall` removes everything except your settings.

## Use

Pick **Creative Live! Motion** in the app's camera list. Do not pick `Creative EbCam Live! Motion`, the raw device. Video is 640×480 at about 13 fps, which is the camera's own rate.

`creative-live-motion` opens the control window: click or drag to aim, save presets, adjust the picture.

On the command line:

```sh
creative-live-motion-ptz goto 40 10 --wait   # degrees: pan -70..70, tilt -30..30
creative-live-motion-ptz center
creative-live-motion-ptz set brightness 20
creative-live-motion-ptz --help              # everything else
```

## Troubleshooting

```sh
systemctl status 'creative-live-motion@*'          # virtual camera node
systemctl --user status 'creative-live-motion@*'   # video and motor
journalctl --user -u 'creative-live-motion@*'
```

- If the motor is disabled after repeated timeouts, or the camera stops responding, replug it.
- Only one camera at a time is supported.

## How it works

1. udev sees the camera and starts two units, both named `creative-live-motion@videoN.service`.
2. The system unit creates the v4l2loopback node and records it in `/run/creative-live-motion-videoN/loopback`.
3. The user unit runs the daemon, which converts video with GStreamer and is the only process that talks to the motor.
4. The control window and the command line are clients of the daemon on the session bus: `io.github.CreativeLiveMotion`, interface in `libexec/creative_live_motion/service.py`.

Image settings and the LED state are in `~/.config/creative-live-motion/settings.json`.

## Development

`make check` runs the tests. They need no camera. Set `CLM_DEBUG=1` for the daemon to log motor timings.

Read [docs/hardware.md](docs/hardware.md) before changing motor code: some USB requests hang the camera until it is replugged.
