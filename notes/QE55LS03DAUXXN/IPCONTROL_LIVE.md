# QE55LS03DAUXXN (2024 Frame) — IP Control Live Evidence

Measured on a QE55LS03DAUXXN (55" Frame, Tizen 9) over IP Control on port 1516
with `scripts/picture_probe.py`, in normal viewing. One input throughout, HDMI 3,
fed by an AV receiver. Nine runs. Seven as the TV was set up: one in `Dynamic` and
four in `Standard` with an SDR signal, two in `StandardHDR` with HDR content (Apple
TV). Then two with Quick Media Switching (QMS) turned off for that input: `Standard`
and `StandardHDR`, from the Apple TV. Game Mode `Off` throughout. A setting was only tried further when the
TV accepted its current value written back; every value was put back afterwards.

## Method Reference And Live Evidence

| Method | Params / Values | Live Evidence | Notes |
| --- | --- | --- | --- |
| `colorSpaceControl` | `colorSpace`: `Auto`, `Native`, `Custom` | ✅ accepted and read back as words, SDR and HDR, all nine runs; the menu's fourth value returned `-32002` each time | |
| `contrastEnhancerControl` | `contrastEnhancer`: `Off`, `Low`, `High` | ✅ accepted and read back, SDR and HDR | |
| `HDRToneMappingControl` | `HDRToneMapping`: `Static`, `Active` | ✅ accepted with HDR content only | Reads back the menu index: `Static` → `0`, `Active` → `1`. In SDR the getter answers `0` and writing it back returns `-32002`. |
| `autoMotionPlusControl` | `autoMotionPlus`: `Off`, `Auto`, `Custom` | ✅ all three accepted and read back with QMS off, SDR and HDR | In the seven earlier runs `Auto` and `Custom` returned `-32002`. |
| `filmModeControl` | `filmMode` | Getter returned `Off`; writing `Off` back returned `-32002`, QMS off included | |
| `digitalCleanViewControl` | `digitalCleanView` | Getter returned `Off` or `Standard`; writing that value back returned `-32002`, QMS off included | Not tried with Auto Motion Plus on `Custom`. |
| `peakBrightnessControl` | `peakBrightness` | ❌ getter returned `-32002`, SDR and HDR | As on the 2025 and 2026 Frames. |
| `localDimmingControl` | `localDimming` | ❌ getter returned `-32002` | As on the 2025 and 2026 Frames. |
| `hdmiBlackLevelControl` | `hdmiBlackLevel` | ❌ `-32601` | |
| `gammaModeControl` | `gammaMode` | Getter returned `BT.1886` in SDR, `ST.2084` in HDR | Setter not tried. |
| `colorSpaceGamutControl` | `colorSpaceGamut` | Getter returned `BT.709` in SDR, `DCI-P3` in HDR | Setter not tried. |
| `gameModeControl` | `gameMode` | Getter returned `Off` | Setter not tried. |
| `autoPowerOffControl` | `autoPowerOff` | Getter returned `4H` | Setter not tried. |

## What this says about the refusals

- **Picture mode is not the reason here**: `Dynamic` and `Standard` gave the same
  refusals.
- **HDR content is the condition for HDR tone mapping**, as the firmware analysis in
  `../T-PTMHDEUC/PICTURE_SETTINGS_GATING.md` predicted.
- **Quick Media Switching blocks Auto Motion Plus.** Turning it off for the input was
  the only setting changed on the TV, and `Auto` and `Custom` were accepted.
- **It is not what blocks Film Mode or Digital Clean View**: both stayed refused. The
  TV's own message is no proof either: it also gave QMS as the reason for HDR tone
  mapping, which the TV accepted with HDR content before QMS was turned off.
- From the Tizen 10 code, not tested: Digital Clean View needs Auto Motion Plus on
  `Custom`, and Film Mode depends on the timing of the signal.
