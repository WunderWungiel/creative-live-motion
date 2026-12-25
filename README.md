# Creative Live! Motion on Linux

Makes the Creative WebCam Live! Motion (USB `041e:4041`) work as a normal webcam, with pan/tilt.

The kernel driver `sq930x` only delivers raw Bayer video, which browsers cannot use. This project converts it and offers it as a virtual camera named **Creative Live! Motion**. It also drives the pan/tilt motor, which the kernel driver does not support.

## Install

There is no release yet, so for now follow [Other distributions](#other-distributions).

Download the package for your distribution from the [latest release](https://github.com/WunderWungiel/creative-live-motion/releases/latest), then run the command in the download folder:

| Distribution | Command |
|---|---|
| Arch Linux | `yay -S creative-live-motion` (AUR, no download needed) |
| Debian 13 | `sudo apt install ./creative-live-motion_*deb13_all.deb` |
| Ubuntu 26.04 | `sudo apt install ./creative-live-motion_*ubuntu26.04_all.deb` |
| Fedora 43 | `sudo dnf install ./creative-live-motion-*.fc43.noarch.rpm` |
| Fedora 44 | `sudo dnf install ./creative-live-motion-*.fc44.noarch.rpm` |
| openSUSE Tumbleweed | `sudo zypper install --allow-unsigned-rpm ./creative-live-motion-*.tw.noarch.rpm` |
| openSUSE Leap 16 | `sudo zypper install --allow-unsigned-rpm ./creative-live-motion-*.lp160.noarch.rpm` |

On Fedora, first enable RPM Fusion, which has the v4l2loopback kernel module:

```sh
sudo dnf install https://download1.rpmfusion.org/free/fedora/rpmfusion-free-release-$(rpm -E %fedora).noarch.rpm
```

After installing the package on Fedora, build that module. This can take a few minutes:

```sh
sudo akmods
```

On any distribution, now plug in the camera, or replug it if it is already connected. It turns to its limits and back to the centre, then video starts.

If the camera does not appear in apps:

- **Kernel headers:** on Arch, Debian, Ubuntu and Fedora, v4l2loopback is built for your kernel, which needs that kernel's headers. Install `linux-headers` (Arch; `linux-lts-headers` or `linux-zen-headers` for those kernels), `linux-headers-amd64` (Debian), `linux-headers-generic` (Ubuntu) or `kernel-devel` (Fedora). openSUSE has a ready-made module.
- **Secure Boot:** it can refuse the v4l2loopback module until you enrol the key that signed it. `sudo modprobe v4l2loopback` then fails with "Key was rejected by service". Enrol the key as your distribution describes, or turn Secure Boot off.

Ubuntu 24.04 is not supported: its `v4l2loopback-ctl` is too old to create a virtual camera on demand.

### Other distributions

You need Python 3 with PyGObject and PyQt6 (including QtMultimedia), GStreamer with the base, good and bad plugins, and v4l2loopback 0.13 or newer with `v4l2loopback-ctl`. Then:

```sh
sudo make install
sudo systemctl daemon-reload
sudo udevadm control --reload
systemctl --user daemon-reload
```

Replug the camera. `sudo make uninstall` removes everything except your settings.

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

- If the motor is disabled after repeated timeouts, or the camera stops responding, replug it. The daemon restarts a stalled stream once, then logs that the camera needs a replug.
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

`packaging/build.sh <target>` builds and checks one package in Docker, from the last commit. Run it without a target for the list.

## License

[GPL-3.0-or-later](LICENSE)
