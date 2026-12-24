# QE55LS03DAUXXN (2024 Frame) — IP Control Live Evidence

Measured on a QE55LS03DAUXXN (55" Frame, Tizen 9) over IP Control on port 1516
with `scripts/picture_probe.py`, in normal viewing. One input throughout, HDMI 3,
fed by an AV receiver. Seven runs: one in `Dynamic` and four in `Standard` with an
SDR signal, two in `StandardHDR` with HDR content (Apple TV). Game Mode `Off` and
Auto Motion Plus `Off` in all of them. A setting was only tried further when the
TV accepted its current value written back; every value was put back afterwards.

## Method Reference And Live Evidence

| Method | Params / Values | Live Evidence | Notes |
| --- | --- | --- | --- |
| `colorSpaceControl` | `colorSpace`: `Auto`, `Native`, `Custom` | ✅ accepted and read back as words, SDR and HDR, all seven runs; the menu's fourth value returned `-32002` each time | |
| `contrastEnhancerControl` | `contrastEnhancer`: `Off`, `Low`, `High` | ✅ accepted and read back, SDR and HDR | |
| `HDRToneMappingControl` | `HDRToneMapping`: `Static`, `Active` | ✅ accepted with HDR content only | Reads back the menu index: `Static` → `0`, `Active` → `1`. In SDR the getter answers `0` and writing it back returns `-32002`. |
| `autoMotionPlusControl` | `autoMotionPlus`: `Off`, `Auto`, `Custom` | Getter returned `Off`; `Off` accepted, `Auto` and `Custom` returned `-32002` in every run | Accepted on the 2025 Frame. Reason not established, see below. |
| `filmModeControl` | `filmMode` | Getter returned `Off`; writing `Off` back returned `-32002` | |
| `digitalCleanViewControl` | `digitalCleanView` | Getter returned `Off`; writing `Off` back returned `-32002` | |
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
- **Auto Motion Plus, Film Mode and Digital Clean View are refused together**, with
  and without a moving picture. The owner found that the TV gives Quick Media
  Switching (QMS) as the reason. These runs were made with it on; the same settings
  with it off are still to be measured.
