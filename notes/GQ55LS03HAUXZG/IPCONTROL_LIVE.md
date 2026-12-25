# GQ55LS03HAUXZG (2026 Frame, 55") — IP Control Live Evidence

Measured on a GQ55LS03HAUXZG (55" The Frame, model year 2026, EU, firmware
`T-PTMHDEUC-0100-1245.5`, model string `26_PTM_FTV`) over IP Control on port 1516,
on 2026-12-14 (getters: each `*Control` method called with no params besides
`AccessToken`) and on 2026-12-25 (setters and input list, own sections at the end; same
firmware). Every row is a live call; a method absent here was not tried, not shown to be
missing. Same JSON-RPC envelope and `createAccessToken` pairing as
`../QN55LS03FAFXZA/IPCONTROL_DECOMPILED.md`; the 2025 firmware library this model's family
descends from is in `../T-PTMDDEUC/IPCONTROL_LIVE.md`.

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

## Picture setters, 2026-12-25

HDMI4, a game console with HDR output. Written with `scripts/picture_probe.py` or the same
calls, read back, and put back afterwards. "Refused" is `-32002`. One run per state; between
the first two only the device type of the input was changed on the TV. Where the value the TV
already had was refused, no other value was tried: the cell then says "current refused".

| Setting | Type PC, `DynamicPCHDR`, Game Off | Type game console, `GameHDR`, Game On | `Eco` (SDR) at the start, Game Off | `StandardHDR`, Game Off |
| --- | --- | --- | --- | --- |
| `autoMotionPlusControl` | `Auto`, `Custom` refused; `Off` taken | same | `Off`, `Auto`, `Custom` taken | `Custom`, `Auto` taken |
| `hdmiBlackLevelControl` | `Auto`, `Normal`, `Low` taken | same | current refused (`Auto`) | not tried |
| `contrastEnhancerControl` | `Off`, `Low`, `High` taken | same | same | not tried |
| `colorSpaceControl` | `Auto`, `Native`, `Custom` taken; `Normal` refused | same | same | not tried |
| `HDRToneMappingControl` | `Static`, `Active` taken, read back as words | same | current refused (`Static`) | not tried |
| `filmModeControl` | current refused (`Off`) | same | same | not tried |
| `digitalCleanViewControl` | current refused (`Off`) | same | current refused (`Standard`); `Off`, `High` taken with Auto Motion Plus on `Custom` | `High` taken with Auto Motion Plus on `Custom` |
| blur, judder reduction | not tried | not tried | current refused (10), Auto Motion Plus on `Custom` | 3 taken with Auto Motion Plus on `Custom` |
| LED Clear Motion | not tried | not tried | current refused (`Off`), Auto Motion Plus on `Custom` | `On` taken with Auto Motion Plus on `Custom` |
| `localDimmingControl`, `peakBrightnessControl` | read refused | read refused | read refused | not tried |

- `gameModeControl` takes `Off` and `On`.
- In the `Eco` run the picture mode was read only once, about 4 s after Game Mode went off.
  This TV changes to an HDR mode some seconds after that (next point), so the later rows of
  that column may belong to another mode. Blur, judder and LED Clear Motion were also written
  with other values there than in `StandardHDR`, so the two columns do not show that SDR
  refuses them.
- After Game Mode goes off, the TV shows an SDR picture mode first and the HDR one some
  seconds later (`Standard` at 2 s, `StandardHDR` at 12 s). Each keeps its own values, so a
  value read or written in between belongs to the SDR mode.
- `Auto` and `Custom` for Auto Motion Plus were refused with the input set to PC and Game
  Mode off. No Quick Media Switching entry was found in this TV's menu, and
  `menu/system/quick-media-switching` read `0` (off) later the same day. It was not read
  while the input was set to PC, so Quick Media Switching is not ruled out.

## Input list on the quick-settings channel, 2026-12-25

`get.extsources` lists TV, HDMI4 (the only HDMI input connected) and DLNA servers:

- `s/source.layer.hdmi@HDMI4`, with the title the TV shows: `PC` at first, and the new name
  at once after renaming the input on the TV.
- `powerState` was `1` with the console on and `2` with it in standby; entry and title stayed.
- Answered in TV standby as well, with HDMI4 as the current source.
- `launch.extsource` switched to TV and back to HDMI4 (status 100), and
  `inputSourceControl` read `HDMI4` afterwards.
