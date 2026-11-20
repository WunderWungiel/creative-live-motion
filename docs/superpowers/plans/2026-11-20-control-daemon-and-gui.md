# Control daemon and GUI implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A per-user daemon owns the camera (video pipeline and motor) and exposes it on D-Bus. A PyQt6 window moves the camera and changes image controls live.

**Architecture:** The root system service only allocates the v4l2loopback node, then stays active. A systemd user service, started from the same udev event through `SYSTEMD_USER_WANTS`, runs `creative-live-motion-daemon`. The daemon runs the GStreamer pipeline in-process, owns the usbfs handle in a single motor worker thread, calibrates on start and serves `io.github.CreativeLiveMotion` on the session bus. The CLI and the GUI are D-Bus clients.

**Tech Stack:** Python 3.14, PyGObject (Gst 1.28, Gio, GLib), PyQt6 with QtDBus, systemd 262, udev, `unittest` (pytest is not installed).

**Spec:** the "Design" section below, agreed in conversation on 2026-11-20, plus `HANDOFF.md` for the protocol and the hardware hazards.

## Design

- **Process split.** `creative-live-motion@videoN.service` (system, root) allocates the loopback with `v4l2loopback-ctl add` and records `LOOPBACK INODE` in `/run/creative-live-motion-videoN/loopback`. It becomes `Type=oneshot` + `RemainAfterExit=yes` and no longer runs the converter. Its runtime directory becomes mode `0755` so the user can read that file. Teardown (`stop`, the EBUSY retry) stays as it is.
- **User service.** `creative-live-motion@videoN.service` (user) has `BindsTo=dev-videoN.device` and runs `creative-live-motion-daemon /dev/videoN`. It is pulled in by `ENV{SYSTEMD_USER_WANTS}` in `udev/80-creative-live-motion.rules`.
- **Daemon.** It waits up to 15 s for the loopback file. It finds the USB device that owns the video node through sysfs, then opens the camera for motor control and applies the saved settings. Then it starts the pipeline, calibrates, and goes to the saved LED state. Only the motor worker thread touches usbfs. D-Bus reads are served from cached state.
- **Motor coalescing.** `GoTo`/`Move` replace the pending target. They never queue up. `Move` is relative to the pending target, so held arrow keys accumulate. The worker moves pan, then tilt. After each axis it rereads the pending target.
- **Pipeline.** `v4l2src device=SRC io-mode=mmap ! video/x-bayer,format=rggb,width=640,height=480,framerate=13/1 ! bayer2rgb ! videobalance ! gamma ! videoconvert ! video/x-raw,format=YUY2 ! v4l2sink device=LOOP sync=false`. On a bus error it restarts the pipeline after 3 s and leaves the motor alone.
- **Controls.** All D-Bus values are integers.

  | name | kind | min | max | step | default | maps to |
  |---|---|---|---|---|---|---|
  | exposure | V4L2 `0x00980911` | from QUERYCTRL | | | | sq930x |
  | gain | V4L2 `0x00980913` | from QUERYCTRL | | | | sq930x |
  | brightness | software | −100 | 100 | 1 | 0 | `videobalance.brightness = v/100` |
  | contrast | software | 0 | 200 | 1 | 100 | `videobalance.contrast = v/100` |
  | saturation | software | 0 | 200 | 1 | 100 | `videobalance.saturation = v/100` |
  | hue | software | −100 | 100 | 1 | 0 | `videobalance.hue = v/100` |
  | gamma | software | 10 | 300 | 1 | 100 | `gamma.gamma = v/100` |

  Out-of-range values are clamped. An unknown name is a D-Bus error.
- **Settings.** The daemon stores control values and the LED state in `$XDG_CONFIG_HOME/creative-live-motion/settings.json`, falling back to `~/.config`. It writes the file atomically (tmp + rename). A missing or corrupt file gives the defaults. The GUI keeps presets in QSettings.
- **D-Bus API.** Bus name `io.github.CreativeLiveMotion`, object `/io/github/CreativeLiveMotion`, interface `io.github.CreativeLiveMotion.Camera1`.
  - Methods: `GoTo(i pan, i tilt)`, `Move(i dpan, i dtilt)`, `Center()`, `Calibrate()`, `SetLed(b on)`, `DescribeControls() → a(siiiii)` (name, min, max, step, default, value), `SetControl(s name, i value) → i` (the applied value), `ResetControls()`.
  - Properties, read-only, with `org.freedesktop.DBus.Properties.PropertiesChanged`: `Pan i`, `Tilt i`, `TargetPan i`, `TargetTilt i`, `State s` (`calibrating` | `moving` | `idle` | `error` | `disabled`), `Calibrated b`, `Led b`, `Error s`, `Controls a{si}`.
- **GUI.** One window with three parts.
  - Position pad: a 140°×60° rectangle drawn at 7:3. Click or drag sets the target. A ring marks the target and a dot shows the estimated position, animated at `SECONDS_PER_DEGREE` (estimate 0.023, measured in Task 8), pan first and then tilt.
  - Arrows and the keyboard arrow keys nudge by a selectable 1°, 5° or 10°. Center, Calibrate and LED buttons, plus presets (save, click, remove).
  - Image sliders built from `DescribeControls`, plus "Reset". The window shows "Camera not connected" and enables itself when the bus name appears (`QDBusServiceWatcher`).
- **Preview.** A toggle in the GUI opens the loopback node read-only (v4l2loopback allows several readers).

## Global Constraints

- Hardware rules from `HANDOFF.md` hold: no GPIO reads (`0x0105`, `0x0305`) while the motor moves, status polls at least `0.0156` s apart, `SPEED = 11`.
- No new dependencies beyond what is installed: python-gobject, gstreamer plugins, python-pyqt6. Tests use `unittest`.
- Python code lives in the package `libexec/creative_live_motion/`. Entry scripts in `libexec/` add their own directory to `sys.path`, which works the same once they are installed to `/usr/lib/creative-live-motion/`. Scripts keep `#!/usr/bin/python3 -I`.
- Tests: `python3 -m unittest discover -s tests -t .` from the repo root. `tests/__init__.py` puts `libexec/` on `sys.path`.
- One camera is supported. A second daemon that cannot own the bus name logs an error and exits 1.
- After every hardware step: `v4l2-ctl -d /dev/videoN --stream-mmap --stream-count=26 --stream-to=/dev/null` on the loopback node shows about 12.7 fps.

## Review Focus

- **Rapid drags, clicks or held keys.** The camera receives one command at a time and ends at the last target. Test: `test_coalesces_targets` in Task 3.
- **Camera unplugged mid-move.** The worker sees `PtzError` from an `OSError` and sets `State=error`. The daemon does not traceback, and systemd stops it through `BindsTo`. Test: `test_usb_error_sets_error_state` in Task 3.
- **Daemon absent or restarting while the GUI is open.** The GUI disables its controls, shows "Camera not connected" and recovers when the name reappears. Test: `test_window_tracks_service` in Task 9.
- **Corrupt or partial settings file.** The defaults load and the file is rewritten on the next change. Test: `test_corrupt_settings_give_defaults` in Task 4.
- **Root unit not updated, so the loopback file never appears.** The daemon exits 1 after 15 s with a message naming the missing file. Test: `test_missing_loopback_times_out` in Task 6.

---

### Task 1: Check whether Windows image controls are hardware

**Files:**
- Modify: `HANDOFF.md` (item 4 of Open work)

- [ ] **Step 1:** Run Ghidra headless on `windows/app/Drivers/English/P0870Dev.sys` with a decompile-all post-script into the scratchpad. Find the KS `PROPSETID_VIDCAP_VIDEOPROCAMP` handler (brightness = property id 0). Check whether the set path issues `bRequest 0x0c` writes or only stores values for the frame-processing code.
- [ ] **Step 2:** Record the finding in `HANDOFF.md` item 4. If sensor registers are written, add them to the Design table as V4L2-style hardware controls in a follow-up. Do not change this plan's software controls.
- [ ] **Step 3:** Commit `docs: record where Windows image controls are applied`.

### Task 2: PTZ module with in-memory state

**Files:**
- Create: `libexec/creative_live_motion/__init__.py`, `libexec/creative_live_motion/ptz.py`, `tests/__init__.py`, `tests/fake_camera.py`, `tests/test_ptz.py`

**Interfaces:**
- Produces: `ptz.PtzError`, `ptz.Camera(node)` (same methods as today), `ptz.PtzState` (dataclass: `calibrated, pan, tilt, pan_offset, tilt_offset, failures, disabled, led`), `ptz.Motor(cam, state, sleep=time.sleep, clock=time.monotonic)` with `move(axis, delta) -> bool`, `calibrate()`, `goto(pan, tilt)`. Also `ptz.usb_node_for_video(video_node: str) -> str`, which walks `/sys/class/video4linux/videoN/device/..` up to the dir with `busnum`/`devnum`, and the constants `PAN, TILT, PAN_MIN, PAN_MAX, TILT_MIN, TILT_MAX, POLL_INTERVAL`.

- [ ] **Step 1: Write the failing tests.** `FakeCamera` simulates positions in steps, switches at pan −70 and tilt +30, and a move that lasts `n` polls. It raises `AssertionError` when `at_switch` is called while it is moving.
  - `test_calibrate_sequence`: from pan 10, tilt 0, the ends are `(pan, tilt) == (0, 0)`, `calibrated` is true, and the command log equals the 5 steps of `FUN_0001517e`.
  - `test_goto_clamps`: `goto(100, -50)` ends at `(70, -30)`.
  - `test_poll_interval`: consecutive `moving()` calls are at least `POLL_INTERVAL` apart, using the fake clock.
  - `test_no_switch_read_while_moving`: runs `calibrate` and 20 random `goto`s without an AssertionError.
  - `test_usb_node_for_video`: uses a temp sysfs tree passed as `sysfs_root`.
- [ ] **Step 2:** Run `python3 -m unittest tests.test_ptz -v`. Expected: ImportError.
- [ ] **Step 3:** Move `UsbCtrl`, `Camera`, `Motor` and the constants from `libexec/creative-live-motion-ptz` into `ptz.py` without changing them. Replace `State` with `PtzState`, drop the file and flock, and inject `sleep` and `clock`. `goto` is pan then tilt. Keep all `FUN_` comments and the three documented deviations.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit `Move pan/tilt code into a package with in-memory state`.

### Task 3: Motor worker

**Files:**
- Create: `libexec/creative_live_motion/motor.py`, `tests/test_motor.py`

**Interfaces:**
- Consumes: `ptz.Motor`, `ptz.PtzState`, `ptz.PtzError`.
- Produces: `motor.MotorWorker(motor: ptz.Motor, on_change: Callable[[dict], None])` with `start()`, `stop()`, `goto(pan, tilt)`, `move(dpan, dtilt)`, `calibrate()`, `set_led(on)`, `snapshot() -> dict` (keys `pan, tilt, target_pan, target_tilt, state, calibrated, led, error`). `on_change` is called from the worker thread, and the daemon marshals it with `GLib.idle_add`.

- [ ] **Step 1: Write the failing tests**, using `FakeCamera` with slow moves.
  - `test_coalesces_targets`: issue 50 `goto`s while the first move runs. The fake records fewer than 6 move commands and the final position is the last target.
  - `test_move_accumulates`: `move(5, 0)` ×4 from 0 gives target and final pan 20.
  - `test_calibrate_then_pending_goto`: a `goto` sent during calibration runs after it.
  - `test_usb_error_sets_error_state`: the fake raises `PtzError` on `motor_command`, so `snapshot()['state'] == 'error'`, `error` is non-empty, and the thread is still alive.
  - `test_targets_clamped`: `goto(500, 500)` gives target `(70, 30)`.
- [ ] **Step 2:** Run `python3 -m unittest tests.test_motor -v`. Expected: ImportError.
- [ ] **Step 3:** Implement it with one `threading.Thread`, a `threading.Condition` and the pending fields (`target`, `want_calibrate`, `want_led`). Requests that arrive during calibration stay pending. After an error, the next request retries. `disabled` mirrors `PtzState.disabled`.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit `Add motor worker that coalesces targets`.

### Task 4: Controls and settings

**Files:**
- Create: `libexec/creative_live_motion/v4l2.py`, `libexec/creative_live_motion/controls.py`, `libexec/creative_live_motion/settings.py`, `tests/test_controls.py`, `tests/test_settings.py`

**Interfaces:**
- Produces:
  - `v4l2.query(fd, cid) -> (min, max, step, default)`, `v4l2.get(fd, cid) -> int`, `v4l2.set(fd, cid, value)`.
  - `controls.Control` (dataclass: `name, min, max, step, default, kind` where kind is `'v4l2'|'software'`, plus `cid` and `element, prop, scale`).
  - `controls.SOFTWARE` (the table in the Design), `controls.HARDWARE = {'exposure': 0x00980911, 'gain': 0x00980913}`, `controls.clamp(ctrl, value) -> int`.
  - `settings.load(path) -> dict` (`{'controls': {name: int}, 'led': bool}`), `settings.save(path, data)`, `settings.default_path() -> str`.

- [ ] **Step 1: Write the failing tests.**
  - `test_ioctl_numbers`: `VIDIOC_G_CTRL == 0xC008561B`, `VIDIOC_S_CTRL == 0xC008561C`, `VIDIOC_QUERYCTRL == 0xC0445624`.
  - `test_clamp`: brightness 500 → 100, contrast −5 → 0.
  - `test_software_scale`: gamma 150 → 1.5.
  - `test_corrupt_settings_give_defaults`: the file contents `{"controls": 3` and `[]` both load `{'controls': {}, 'led': True}`.
  - `test_save_is_atomic`: no `.tmp` is left behind and the reloaded data is equal.
- [ ] **Step 2:** Run `python3 -m unittest tests.test_controls tests.test_settings -v`. Expected: ImportError.
- [ ] **Step 3:** Implement it. `v4l2` uses `fcntl.ioctl` with `struct` packing: `v4l2_control` is `<Ii`, and `v4l2_queryctrl` is `<II32siiiiII` padded to 68 bytes.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit `Add V4L2 and software image controls with settings`.

### Task 5: Pipeline

**Files:**
- Create: `libexec/creative_live_motion/pipeline.py`, `tests/test_pipeline.py`

**Interfaces:**
- Produces: `pipeline.describe(src, sink) -> str` (the Design launch string), `pipeline.Pipeline(src: str, sink: str, desc: str | None = None)` with `start()`, `stop()` and `set_software(ctrl: controls.Control, value: int)`. It restarts itself 3 s after a bus `ERROR`, using `GLib.timeout_add_seconds`.

- [ ] **Step 1: Write the failing tests.**
  - `test_describe`: the string contains `bayer2rgb ! videobalance name=balance ! gamma name=gamma ! videoconvert`.
  - `test_runs_and_sets`: with `desc` built from `videotestsrc num-buffers=30 ! video/x-raw,width=640,height=480 ! rgb2bayer ! video/x-bayer,format=rggb ! bayer2rgb ! videobalance name=balance ! gamma name=gamma ! videoconvert ! fakesink`, run a GLib loop for 1 s, `set_software(brightness, 50)`, and check that `balance.get_property('brightness') == 0.5`.
  - `test_restarts_after_error`: with a `desc` whose source errors (`v4l2src device=/nonexistent`), there are at least 2 start attempts within 4 s.
- [ ] **Step 2:** Run `python3 -m unittest tests.test_pipeline -v`. Expected: ImportError.
- [ ] **Step 3:** Implement it with `Gst.parse_launch` and a bus watch.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit `Run the conversion pipeline in-process with live filters`.

### Task 6: D-Bus service and daemon

**Files:**
- Create: `libexec/creative_live_motion/service.py`, `libexec/creative-live-motion-daemon`, `tests/test_service.py`
- Delete: `libexec/creative-live-motion` (replaced by `pipeline.py`)

**Interfaces:**
- Consumes: `MotorWorker`, `Pipeline`, `controls`, `settings`, `ptz.usb_node_for_video`.
- Produces: `service.INTROSPECTION` (XML for the Design API), `service.CameraService(conn, worker, pipeline, video_fd, settings_path)`, `service.wait_for_loopback(video_node, timeout=15, run_root='/run') -> str`, and `daemon.main(argv) -> int`.

- [ ] **Step 1: Write the failing tests.** These run under `dbus-run-session -- python3 -m unittest tests.test_service`, and the test file skips itself if `DBUS_SESSION_BUS_ADDRESS` is unset. They use a fake worker, a fake pipeline and `video_fd=None`, so the hardware controls are absent.
  - `test_goto_calls_worker`.
  - `test_set_control_clamps_and_persists`: `SetControl('brightness', 500)` returns 100, the settings file has 100, and `PropertiesChanged` carries `Controls`.
  - `test_unknown_control_errors`.
  - `test_state_signal`: a worker `on_change` produces `PropertiesChanged` with `State`.
  - `test_missing_loopback_times_out`: `wait_for_loopback('/dev/video9', timeout=0.2, run_root=tmp)` raises with the path in the message.
- [ ] **Step 2:** Run it. Expected: ImportError.
- [ ] **Step 3:** Implement `CameraService` with `Gio.bus_own_name_on_connection` and `register_object`. `daemon.main` follows the startup order in the Design. It handles SIGTERM with `GLib.unix_signal_add` → stop the pipeline, stop the worker, quit.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit `Add control daemon with D-Bus interface`.

### Task 7: CLI as D-Bus client

**Files:**
- Modify: `libexec/creative-live-motion-ptz` (rewrite)
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes: the D-Bus API.
- Produces: `creative-live-motion-ptz status | calibrate | center | goto PAN TILT | pan DEG | tilt DEG | led on|off | set NAME VALUE | controls | wait`. `wait` blocks until `State` is not `moving`/`calibrating`. Movement commands return as soon as they are accepted, unless `--wait` is given.

- [ ] **Step 1: Write the failing tests** against the Task 6 service with the fake worker, under `dbus-run-session`: `test_status_output` and `test_daemon_missing_message` (exit 1, "daemon not running").
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement it with `Gio.DBusProxy`.
- [ ] **Step 4:** Run them. Expected: PASS.
- [ ] **Step 5:** Commit `Make the pan/tilt CLI a client of the daemon`.

### Task 8: Units, udev, install target, hardware check

**Files:**
- Modify: `systemd/creative-live-motion@.service`, `libexec/creative-live-motion-device`, `udev/80-creative-live-motion.rules`
- Create: `systemd/user/creative-live-motion@.service`, `Makefile` (`install` with `DESTDIR`, `PREFIX=/usr`)

- [ ] **Step 1:** Make the edits from the Design. `device start` exits 0 after writing the state file. The user unit gets `Restart=on-failure` and `RestartSec=3s`.
- [ ] **Step 2:** The user runs `sudo make install && sudo udevadm control --reload && systemctl --user daemon-reload`. Then they replug the camera.
- [ ] **Step 3: Verify.**
  - `systemctl --user status 'creative-live-motion@*'` is active.
  - The camera calibrates on plug-in.
  - The health check shows about 12.7 fps.
  - `creative-live-motion-ptz goto 40 10 --wait` works.
  - `creative-live-motion-ptz set brightness 50` visibly brightens video in Firefox.
  - Measure `SECONDS_PER_DEGREE` from the daemon's journal move durations (the worker logs `pan 0→70 in X s` at debug level).
  - Unplug: both units stop and the loopback is deleted.
- [ ] **Step 4:** Commit `Run the daemon as a systemd user service`.

### Task 9: GUI

**Files:**
- Create: `libexec/creative_live_motion/gui/__init__.py`, `gui/client.py`, `gui/pad.py`, `gui/window.py`, `libexec/creative-live-motion-gui`, `data/creative-live-motion.desktop`, `tests/test_gui.py`
- Modify: `Makefile` (install the GUI script to `/usr/bin` as a symlink, and the desktop file)

**Interfaces:**
- Consumes: the D-Bus API.
- Produces: `client.CameraClient(QObject)` with signals `available(bool)`, `changed(dict)`, `controls_changed(dict)`, and methods mirroring the D-Bus calls. Also `pad.PositionPad(QWidget)` with signal `target_chosen(int, int)`, slots `set_position(int, int)`, `set_target(int, int)`, `set_moving(bool)`, and the pure helpers `to_degrees(rect, point) -> (int, int)` and `to_point(rect, pan, tilt)`. `window.MainWindow(client)`.

- [ ] **Step 1: Write the failing tests** (`QT_QPA_PLATFORM=offscreen`).
  - `test_pad_mapping`: the centre point gives (0, 0), the top-left gives (−70, 30), and outside points clamp.
  - `test_pad_aspect`: the drawn rect is 7:3 inside any widget size.
  - `test_window_tracks_service`: with a fake client, `available(False)` disables the controls and shows "Camera not connected".
  - `test_sliders_from_controls`: one slider per described control, with its range.
- [ ] **Step 2:** Run `QT_QPA_PLATFORM=offscreen python3 -m unittest tests.test_gui -v`. Expected: ImportError.
- [ ] **Step 3:** Implement the pieces.
  - `client` uses `QDBusInterface`, `QDBusServiceWatcher` and a `PropertiesChanged` connection.
  - Slider changes are sent at most every 50 ms (QTimer coalescing).
  - Arrow keys send `Move` with the step.
  - Presets go in `QSettings('creative-live-motion', 'gui')`.
- [ ] **Step 4:** Run the tests. Expected: PASS. Then do a manual run against the real daemon, with the health check.
- [ ] **Step 5:** Commit `Add PyQt6 control window`.

### Task 10: Preview

**Files:**
- Modify: `gui/window.py`. Create: `gui/preview.py`

- [ ] **Step 1:** `preview.Preview(QWidget)` uses QtMultimedia (`QMediaDevices.videoInputs()` filtered by description "Creative Live! Motion", plus `QCamera`, `QMediaCaptureSession` and `QVideoWidget`). It is toggled by a checkbox and off by default. If no matching input exists, it shows a label instead.
- [ ] **Step 2:** Manual check: the preview runs while Firefox also shows the camera, and the health check still shows about 12.7 fps.
- [ ] **Step 3:** Commit `Add optional preview to the control window`.

### Task 11: Handoff

- [ ] Update `HANDOFF.md`: the new architecture, install steps, D-Bus API summary, and that open item 2 is done. Commit `docs: update handoff for daemon and GUI`.
