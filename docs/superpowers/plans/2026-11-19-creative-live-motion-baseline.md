# Creative Live! Motion hardware baseline

Tested on Arch Linux on 2026-11-19 with kernel `7.2.15-arch1-1`, v4l-utils `1.32.0` and GStreamer `1.28.9`.

## Physical capture

- `lsusb -t` showed `sq930x` bound on bus 008, port 005. `lsusb -d 041e:4041` identified the Creative Live! Motion.
- `v4l2-ctl --list-devices` found `/dev/video0`. `udevadm info --query=property --name=/dev/video0` confirmed USB vendor `041e`, product `4041`, interface `00`, driver `sq930x` and `ID_V4L_CAPABILITIES=:capture:`. The node had the `uaccess` tag and was accessible to the desktop user.
- `v4l2-ctl --list-formats-ext` reported only 8-bit `RGGB` Bayer at 320×240 and 640×480. The active 640×480 mode reported an unknown frame interval (`0/0`). The 100-frame mmap test exited successfully at about 12.7 fps.

```sh
v4l2-ctl -d /dev/video0 --list-formats-ext
v4l2-ctl -d /dev/video0 --stream-mmap --stream-count=100 --stream-to=/dev/null
```

## Direct app access

| App | Physical camera result |
| --- | --- |
| Firefox 160.0 | Exposed one video input, then `getUserMedia` returned `NotReadableError` with “Starting videoinput failed”. |
| Chromium 156.0.8078.79 | Exposed no video inputs and `getUserMedia` returned `NotFoundError`. |
| FFplay 9.0.2 | Direct preview reported an unknown frame interval and reached the 10-second timeout. |

The browsers ran on the desktop with temporary profiles and automatic permission approval for a localhost test page. Both probes used the real camera.

## GStreamer conversion and preview

The camera streamed into `bayer2rgb` at 640×480, followed by YUY2 conversion. The unrestricted pipeline negotiated `120/1` caps despite the measured 12.7 fps. Explicit `13/1` caps negotiated successfully and the native X11 preview reported about 12.7 fps with zero drops in its periodic reports, then reached EOS. A second `videoconvert` negotiated `BGRx` for `ximagesink`.

```sh
gst-launch-1.0 -v v4l2src device=/dev/video0 num-buffers=60 io-mode=mmap \
  ! 'video/x-bayer,format=rggb,width=640,height=480,framerate=13/1' \
  ! bayer2rgb ! videoconvert ! 'video/x-raw,format=YUY2' \
  ! videoconvert ! fpsdisplaysink text-overlay=false video-sink=ximagesink sync=false
```

The preview displayed locally. A generated RGGB reference passed through the Bayer-to-YUY2 conversion and decoded to RGB `(252, 0, 0)` for red and `(0, 0, 250)` for blue. A visual check with known objects in front of the physical camera remains pending. On this host, `pacman -Qo` identified `gst-plugins-bad-libs` as the package providing `bayer2rgb`.

## Loopback prototype

Arch’s `v4l2loopback-dkms` and `v4l2loopback-utils` (both `0.15.4-2`) were installed against the running kernel’s matching headers. A temporary loopback labeled `Creative Live! Motion` received `/dev/video1` on this host. The loopback used exclusive capabilities, which advertise capture after the writer starts. [v4l2loopback documentation](https://github.com/v4l2loopback/v4l2loopback#options)

```sh
sudo modprobe v4l2loopback devices=0
sudo v4l2loopback-ctl add --name 'Creative Live! Motion' --exclusive-caps 1
# Substitute the node printed by v4l2loopback-ctl.
./libexec/creative-live-motion /dev/video0 /dev/video1
```

The loopback advertised `YUYV` at 640×480 and 13 fps. `v4l2-ctl` received 50 frames at about 12.7 fps. With the writer already running, the local browser probes explicitly selected the named loopback and captured these results.

| App | Frame delivery |
| --- | --- |
| Firefox 160.0 | 33 presented frames in 2.5 seconds at 640×480. Firefox also listed the physical device as `Creative EbCam Live! Motion`, which its automatic first-device selection had attempted to open. |
| Chromium 156.0.8078.79 | 32 presented frames in 2.5 seconds at 640×480. |

Both browsers reported a track setting of 30 fps during this run. The presented frame counts and V4L2 measurements indicate about 13 fps of actual output. The temporary browser profiles automatically approved capture, and Firefox used legacy device enumeration so the probe could request the loopback by device ID before granting access. Release testing still needs each browser’s normal camera picker and a visual check of motion and known red and blue objects.

While the writer was active, this desktop’s PipeWire registry contained a device for the loopback but no `Video/Source` node. Its cached udev capabilities still identified it as `:video_output:` from allocation. Portal discovery needs a separate test after refreshing discovery with the writer running. The installed loopback driver also rejects deletion while any process holds the node open, so automation must account for a reader remaining open during unplug.
