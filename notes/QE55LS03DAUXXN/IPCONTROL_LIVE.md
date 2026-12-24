# QE55LS03DAUXXN (2024 Frame) — IP Control Live Evidence

Measured on a QE55LS03DAUXXN (55" Frame, Tizen 9) over IP Control on port 1516
with `scripts/picture_probe.py`, in normal viewing. One input throughout, HDMI 3,
fed by an AV receiver. Fourteen runs. Seven as the TV was set up: one in `Dynamic` and
four in `Standard` with an SDR signal, two in `StandardHDR` with HDR content (Apple
TV). Then two with Quick Media Switching (QMS) turned off for that input: `Standard`
and `StandardHDR`, from the Apple TV. Last, four in a row from the Apple TV, SDR and
HDR, with QMS on and off, where the settings that depend on Auto Motion Plus were also
tried with it on `Custom`, and one in `FilmmakerModeHDR` with QMS on. Game Mode `Off` throughout. A setting was only tried further when the
TV accepted its current value written back; every value was put back afterwards.

## Method Reference And Live Evidence

| Method | Params / Values | Live Evidence | Notes |
| --- | --- | --- | --- |
| `colorSpaceControl` | `colorSpace`: `Auto`, `Native`, `Custom` | ✅ accepted and read back as words, SDR and HDR, all fourteen runs; the menu's fourth value returned `-32002` each time | |
| `contrastEnhancerControl` | `contrastEnhancer`: `Off`, `Low`, `High` | ✅ accepted and read back, SDR and HDR | |
| `HDRToneMappingControl` | `HDRToneMapping`: `Static`, `Active` | ✅ accepted with HDR content only | Reads back the menu index: `Static` → `0`, `Active` → `1`. In SDR the getter answers `0` and writing it back returns `-32002`. |
| `autoMotionPlusControl` | `autoMotionPlus`: `Off`, `Auto`, `Custom` | ✅ all three accepted and read back with QMS off, SDR and HDR | With QMS on, `Auto` and `Custom` return `-32002`. |
| `filmModeControl` | `filmMode` | Getter returned `Off`; writing `Off` back returned `-32002`, QMS off included | |
| `digitalCleanViewControl` | `digitalCleanView`: `Off`, `Standard`, `High` | ✅ accepted and read back, SDR and HDR | Accepted only with Auto Motion Plus on `Custom`. Otherwise the getter answers and writing its value back returns `-32002`. |
| `AMP.blurReductionControl` | `AMP.blurReduction`: int | ✅ `3` and `10` accepted and read back, SDR and HDR | Accepted only with Auto Motion Plus on `Custom`. Reads `0` otherwise. |
| `AMP.judderReductionControl` | `AMP.judderReduction`: int | ✅ `3` and `10` accepted and read back, SDR and HDR | Accepted only with Auto Motion Plus on `Custom`. Reads `0` otherwise. |
| `AMP.LEDClearMotionControl` | `AMP.LEDClearMotion`: `Off`, `On` | ✅ accepted and read back, SDR and HDR | Accepted only with Auto Motion Plus on `Custom`. |
| `peakBrightnessControl` | `peakBrightness` | ❌ getter returned `-32002`, SDR and HDR | As on the 2025 and 2026 Frames. |
| `localDimmingControl` | `localDimming` | ❌ getter returned `-32002` | As on the 2025 and 2026 Frames. |
| `hdmiBlackLevelControl` | `hdmiBlackLevel` | ❌ `-32601` | |
| `gammaModeControl` | `gammaMode` | Getter returned `BT.1886` in SDR, `ST.2084` in HDR | Setter not tried. |
| `colorSpaceGamutControl` | `colorSpaceGamut` | Getter returned `BT.709` in SDR, `DCI-P3` in HDR | Setter not tried. |
| `gameModeControl` | `gameMode` | Getter returned `Off` | Setter not tried. |
| `autoPowerOffControl` | `autoPowerOff` | Getter returned `4H` | Setter not tried. |

## What this says about the refusals

- **Picture mode is not the reason here**: `Dynamic`, `Standard` and FILMMAKER MODE gave
  the same refusals.
- **HDR content is the condition for HDR tone mapping**, as the firmware analysis in
  `../T-PTMHDEUC/PICTURE_SETTINGS_GATING.md` predicted.
- **Quick Media Switching blocks Auto Motion Plus.** `Auto` and `Custom` were refused
  with it on and accepted with it off, in SDR and HDR.
- **Auto Motion Plus on `Custom` opens four more settings**: Digital Clean View, blur
  reduction, judder reduction and LED Clear Motion. This matches the Tizen 10 code.
- **Film Mode was refused in every state tried**: SDR and HDR, 1080p and 4K, QMS on and
  off. None of those signals is interlaced, and the setting's help text in the firmware
  names broadcast and HDMI 1080i as its inputs.
- **Local dimming and peak brightness look model dependent**: refused in every run.
- The reason the TV shows is no proof: it also gave QMS for HDR tone mapping, which it
  accepts with QMS on as long as HDR content is playing.

## From Home Assistant (10.0.0-beta.1)

Same TV and input, SDR, QMS off. Color space, Auto Motion Plus, noise reduction, blur,
judder and LED Clear Motion were each written from their entity and read back.

- **LED Clear Motion on makes the TV set blur to 0 and judder to 10.** With blur 3 and
  judder 4 written, both were still there 31 s later with LED Clear Motion off, and read
  0 and 10 once it was on.
- **The quick-settings channel does not announce a change made over IP Control**: its
  Picture clarity and Color space tiles kept their old value for the length of the test.

With 10.0.0-beta.2:

- Reading the quick-settings list again after an IP Control write returns the new value:
  both tiles followed 5 to 7 s after the write.
- **Picture size can be set on the quick-settings channel**: Custom, then 16:9 standard.
  The `pictureSize` read over IP Control confirmed it (`16:9`, then `Unknown`, then
  `16:9`). The choices vary: 4:3 was listed earlier that day and not during this test.
- The TV pushed Picture size as greyed out three seconds after the first read and sent
  nothing when it could be chosen again. The next full read showed it.
