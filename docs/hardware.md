# Camera hardware and protocol

Notes for working on the motor code (`libexec/creative_live_motion/ptz.py`). Using the camera does not need them.

## Hazards: read before any motor experiment

- **Never read GPIO while the motor moves.** Requests `0x0105` and `0x0305` stall endpoint 0 for about 1 s, pause the motor so it loses position, and can hang the bridge. Once it was hung, it no longer answered descriptor requests, `USBDEVFS_RESET` failed, and only a physical replug helped. The video service died with it.
- **Poll motor status no faster than about every 15.6 ms.** That is the Windows timer tick that the driver's "1 ms" delay really waits. Polling every 1 ms worked in isolation but is suspect.
- **Never start the stream during a motor command.** The sq930x sensor init at stream start (`ucbus` writes) and the EEPROM read at the start of calibration (GPIO `0x0105` bus reset) share the bridge's internal bus. Together they time out (`ucbus_write failed -110`), and the stream fails with "Buffer pool activation failed". It recovered without a replug. The daemon serialises them with a gate shared by the pipeline (held from start until the first frame), the motor worker (held per action) and V4L2 control writes (they retry while it is busy).
- **Health check after every step.** Read frames from the loopback node with `v4l2-ctl -d /dev/videoN --stream-mmap --stream-count=26 --stream-to=/dev/null` and expect about 12.7 fps. The converter's CPU time does not show whether the stream is dead.
- **Motor speed stays at 11.** Only the low byte of the 16-bit timer value takes effect, at about 0.105 ms × (256 − low byte) per step, so other speed values are erratic: speed 4 steps every 2.0 ms, speed 8 every 3.7 ms, speed 20 faster than 11. Fast stepping risks lost steps. The Windows INF never sets the `Speed` registry value, so Windows always runs at 11.

## Protocol (from `P0870Dev.sys` 1.11.02)

All requests are vendor requests to the device, `bRequest 0x0c`. Linux allows them through usbfs while `sq930x` is bound. "Steps" are half degrees.

| Purpose | Dir | wValue | wIndex | Data |
|---|---|---|---|---|
| Speed | OUT | `0x001b` | 0 | 12 bytes `10 00 VV VV 01 03 02 00 00 00 00 00`, where VV = `0xffff − speed·2500` (LE) |
| Move | OUT | `0x011b` | 0 | 8 bytes `[02 pan / 01 tilt, dir, steps LE16, 0…]`. dir 1 moves toward the switch |
| Run to switch | OUT | `0x011b` | 0 | `[20 pan / 10 tilt, 01, f8, 04, 0…]` |
| Moving | IN 1 | `0x031b` | 0 | bit 0 = pan, bit 4 = tilt |
| Stop | IN 4 | `0x021b` | 0 | used by the driver after timeouts |
| Pan switch | IN 1 | `0x0305` | 0 | bit 0 clear = pressed |
| Tilt switch | IN 1 | `0x0105` | 0 | bit 2 clear = pressed |
| GPIO write | OUT | `(port<<8)\|5` | `value<<8` | port 3: bit 0x02 sensor power (low = on), bit 0x10 LED (low = on). `ptz.py` writes `0xed` (LED on) or `0xfd` (LED off) |
| EEPROM read | IN n | `0x5002` | addr | I2C EEPROM at 0x50. First write port 3 = `0xed`, then port 1 = `fc fc fc fe fe fe ff ff ff` (bus reset) |

- **Range.** Pan runs from −70° to +70° with its switch at −70°. Tilt runs from −30° to +30° with its switch at +30°.
- **Calibration (`FUN_0001517e`).**
  1. If the pan switch is pressed, move pan +30°.
  2. Run pan to its switch, which sets pan to −70.
  3. If the tilt switch is pressed, move tilt −30°.
  4. Run tilt to its switch, which sets tilt to +30.
  5. Move pan +70° and tilt −30°.
- **Offsets.** Per-unit offsets are signed 16-bit values at EEPROM addresses 5 and 7. `0xffff` means 0, and the minimum is −19. They are added when leaving a switch. This unit has none.
- **Status from frame trailers.** While streaming, Windows takes motor status from the 8-byte frame trailer instead of polling: `0x01000000` pan moving, `0x10000000` tilt moving, `0x04000000` clear = pan switch, `0x00040000` clear = tilt switch. `sq930x` drops the trailer (`len - 8` in `sd_pkt_scan`). Getting it would need a kernel patch.
- **EEPROM layout.** Bytes 0–3 hold the USB IDs (`1e 04 41 40`). Writing offsets (`0x5002` OUT, encoding in `FUN_000160c8`) is deliberately not implemented, because a wrong write could change the camera's identity.

`ptz.py` deviates from the driver in three places, each commented in the code. It fixes a driver bug where a move toward a switch overwrites the clamped position. It fixes a second bug where the tilt switch check uses the pan position. And it accepts any whole degree, while the Windows KS properties accept only multiples of 10°.

## Image controls in Windows

Windows exposes brightness, contrast, saturation, sharpness, gamma, white balance, anti-flicker and backlight compensation. All are software. The VideoProcAmp set path is `FUN_0001791a` → `FUN_000174c6` → `FUN_00017354`. It range-checks the value (0..100 for most), stores it in the device extension (brightness `+0x34`, contrast `+0x38`, saturation `+0x3c`, sharpness `+0x40`, white balance `+0x44`, gamma `+0x48`, anti-flicker `+0x50`) and writes it to the registry `Settings` key. It sends no USB request.

The same key holds `DoImgProc`, `DoAutoExpo`, `AutoExpoTarget`, `DoAutoWB` and `DoBackLightCmp`. So Windows runs auto-exposure and auto white balance in software, presumably by writing the exposure and gain registers from frame statistics. `sq930x` has neither.

Face tracking, digital zoom and panorama live in `P0870Evx.sys` and are also pure software.

## Reverse-engineering setup

The vendor files live in `windows/`, which is not in git. The driver is `windows/app/Drivers/English/P0870Dev.sys`. To decompile it, run Ghidra headless (`/opt/ghidra/support/analyzeHeadless`) with a post-script that decompiles every function. Ghidra misses three entry points, which have to be created as functions explicitly:

- `0x154e0`: motor init thread. It reads the EEPROM offsets, turns the LED on, sets speed 11 and calibrates.
- `0x14682`: face-tracking callback.
- `0x1517e`: calibration.

Other addresses of interest:

- `0x14b86`: one motor command plus waiting.
- `0x14e42`: relative move with clamping and offsets.
- `0x177b8`: KS pan/tilt properties.
- `0x16692` / `0x165ae`: custom properties (calibrate, LED, status, offsets, EEPROM).
- `0x1287c`: per-frame handler. It parses the trailer and starts queued moves while streaming.

The Linux `sq930x.c` source (`drivers/media/usb/gspca/`) explains the GPIO and I2C conventions.
