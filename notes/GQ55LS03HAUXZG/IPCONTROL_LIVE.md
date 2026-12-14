# GQ55LS03HAUXZG (2026 Frame, 55") — IP Control Live Evidence

Measured on a GQ55LS03HAUXZG (55" The Frame, model year 2026, EU, firmware
`T-PTMHDEUC-0100-1245.5`, model string `26_PTM_FTV`) over IP Control on port 1516,
on 2026-12-14. Getters only (each `*Control` method called with no params besides
`AccessToken`); no setter was tried. Every row is a live call; a method absent here
was not tried, not shown to be missing. Same JSON-RPC envelope and
`createAccessToken` pairing as `../QN55LS03FAFXZA/IPCONTROL_DECOMPILED.md`; the
2025 firmware library this model's family descends from is in
`../T-PTMDDEUC/IPCONTROL_LIVE.md`.

Three states, measured back to back within three minutes:

- **Standby** — reached from Art Mode; two runs (the first with 21 of the 40
  methods).
- **Art Mode** — woken by Wake-on-LAN, the TV came back into Art Mode
  (`artModeOn`, `pictureMode: "Ambient"`); one run, ~30 s after wake.
- **TV** — Art Mode switched off, HDMI 4 selected; one run, ~25 s later.

IP Remote is on (it needs Power On with Mobile on, see
`../../IP_Control_Protocol_Reference.md`).

## Art Mode does not block the none-ambient methods here

`IP_Control_Protocol_Reference.md` places `pictureModeControl`,
`directVolumeControl` and `directChannelControl` in the none-ambient dispatch
map, answering `-32601` while art is on the panel. On this model and firmware the
picture and volume getters answered normally in Art Mode and in standby:
`pictureModeControl` → `Ambient`, `directVolumeControl` → `14`, as did
`backlightControl`, `colorToneControl` and the `getVideoStates` family. Art Mode
was a single run, so a `-32601` flickering in between (as seen for
`directChannelControl` on another Frame) is not ruled out; in none of the four
runs (two standby, one Art Mode, one TV) did one of them return `-32601`.

In Art Mode and in standby the picture getters return the **Art Mode picture
profile**, not the viewing one: backlight 50 vs 33, colour tone `Warm2` vs
`Standard`, contrast 45 vs 50, sharpness 0 vs 10, contrast enhancer `Off` vs
`Low`, brightness optimisation `Off` vs `On`.

## Method Reference And Live Evidence

| Method | Standby | Art Mode | TV (HDMI 4) | Notes |
| --- | --- | --- | --- | --- |
| `powerControl` | ✅ `powerOff` | ✅ `powerOn` | ✅ `powerOn` | Answers in standby, so it tells standby from on. |
| `artModeControl` | ✅ `artModeOn` | ✅ `artModeOn` | ✅ `artModeOff` | Standby was entered from Art Mode. |
| `getTVStates` | ✅ | ✅ | ✅ | `pictureMode` `Ambient` / `Ambient` / `Gen_327705`; `mute` `muteOn` in standby, `muteOff` when on. `speakerSelect` is lowercase `internal` here, `Internal` from `speakerSelectControl`. Slowest getter: 0.49–0.66 s. |
| `getVideoStates` | ✅ | ✅ | ✅ | `contrast`, `sharpness`, `brightness`, `color`, `tint`; Art Mode profile in standby and Art Mode. |
| `pictureModeControl` | ✅ `Ambient` | ✅ `Ambient` | ✅ `Gen_327705` | `Gen_327705` matches the home-screen id recorded for the Frame Pro (#352). |
| `backlightControl` | ✅ 50 | ✅ 50 | ✅ 33 | |
| `colorToneControl` | ✅ `Warm2` | ✅ `Warm2` | ✅ `Standard` | |
| `brightnessControl`, `contrastControl`, `sharpnessControl`, `colorControl`, `tintControl` | ✅ | ✅ | ✅ | Same values as `getVideoStates` in each state. |
| `contrastEnhancerControl` | ✅ `Off` | ✅ `Off` | ✅ `Low` | |
| `brightnessOptimizationControl` | ✅ `Off` | ✅ `Off` | ✅ `On` | |
| `energySavingSolutionControl` | ✅ `Off` | ✅ `Off` | ✅ `Off` | |
| `motionLightingControl` | ✅ `On` | ✅ `On` | ✅ `On` | |
| `autoMotionPlusControl` | ✅ `Off` | ✅ `Off` | ✅ `Off` | |
| `HDRToneMappingControl` | ✅ `Static` | ✅ `Static` | ✅ `Static` | Reports the word (the 2025 Frame reported `0`). |
| `autoHDRRemasteringControl` | ✅ `Off` | ✅ `Off` | ✅ `Off` | |
| `autoPowerOffControl` | ✅ `4H` | ✅ `4H` | ✅ `4H` | |
| `autoPowerSavingControl` | ✅ `Off` | ✅ `Off` | ✅ `Off` | |
| `gameModeControl` | ✅ `Off` | ✅ `Off` | ✅ `Off` | |
| `inputSourceControl` | ✅ `HDMI4` | ✅ `HDMI4` | ✅ `HDMI4` | Art Mode still reports the last input. |
| `soundModeControl` | ✅ `Standard` | ✅ `Standard` | ✅ `Standard` | |
| `speakerSelectControl` | ✅ `Internal` | ✅ `Internal` | ✅ `Internal` | |
| `directVolumeControl` | ✅ 14 | ✅ 14 | ✅ 14 | |
| `externalSpeakerControl` | ✅ `{}` | ✅ `{}` | ✅ `{}` | Empty result with internal speakers. |
| `getDeviceInformation` | ✅ | ✅ | ✅ | `modelID` `26_PTM_FTV`, `FWVersion`, `serialNumber` (value omitted here). |
| `peakBrightnessControl` | ❌ `-32002` | ❌ `-32002` | ❌ `-32002` | As on the 2025 Frame. |
| `localDimmingControl` | ❌ `-32002` | ❌ `-32002` | ❌ `-32002` | |

### Methods that returned `-32601` in all three states

`getVolume`, `getMute`, `getAmbientMode`, `getPanelResolution`, `getProductType`,
`getCodec`, `getSwVersion`, `getIPControlState`, `getBasicInfo`, `getDeviceName` —
although the 2025 library (`../T-PTMDDEUC/IPCONTROL_LIVE.md`) lists them as
getters. These answered in 20–65 ms; all other calls took 90–320 ms, except
`getTVStates` (0.49–0.66 s) and `externalSpeakerControl` (up to 0.65 s).

## Transport

- Ports: 1516, 8001 and 8002 open in every state; **9197 (UPnP) closed in standby
  and open in Art Mode and TV**; 1515 refused throughout.
- A request with Python `urllib` defaults (adds `User-Agent`,
  `Accept-Encoding: identity`, `Connection: close`, no `Accept`) got **HTTP 400
  for every method** (measured in standby); the same calls with only `Accept`,
  `Content-Type` and `Content-Length`, as `api/ipcontrol.py` sends them, answered
  normally seconds later. Which header the TV objects to was not isolated.
