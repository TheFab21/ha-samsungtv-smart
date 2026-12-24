# QE32LS03CBUXXN (2023 Frame, FHD) — IP Control Live Evidence

Measured on a QE32LS03CBUXXN (32" Frame, 2023) over IP Control, from the Home Assistant
entities of 10.0.0-beta.4. TV set-top box on HDMI, picture mode `Dynamic`. This model
has no Quick Media Switching (model flag). Every value was put back afterwards.

| Method | Values tried | Live Evidence |
| --- | --- | --- |
| `colorSpaceControl` | `Auto`, `Native` | ✅ accepted and read back; the quick-settings tile follows |
| `autoMotionPlusControl` | `Off`, `Auto`, `Custom` | ✅ all three accepted |
| `AMP.judderReductionControl` | `3`, `10` | ✅ on `Custom`; `-32002` on `Auto`. Reads `10` on `Auto`, where the 2024 Frame reads `0` |
| `AMP.LEDClearMotionControl` | `On`, `Off` | ✅ on `Custom`; `-32002` on `Auto` |
| `digitalCleanViewControl` | `Off`, `Standard`, `High` | `Off` and `Standard` ✅ on `Custom`; `High` returned `-32002` there each of the three times it was tried, up to 8 s after the switch. Refused on `Off` too |
| `AMP.blurReductionControl` | getter only | ❌ unavailable, on `Auto` and on `Custom` |
| `localDimmingControl` | getter only | ❌ unavailable |

- **A refusal is not always a state to change**: `High` noise reduction works on the
  2024 Frame with the same settings, so here the value itself seems missing. The
  integration reads Auto Motion Plus after such a refusal and says so when it is
  already on `Custom`.
- **The art app stops answering a while after Art Mode ends.** With the TV on an input,
  restarts of Home Assistant found it answering 5 minutes after Art Mode, and silent
  after 14 minutes and after 2 to 3 hours. The art WebSocket still connects, on 8001 and
  8002. It answered again in each case once Art Mode was on. With the TV off the outcome
  varied from one restart to the next, unexplained.
- Hypothesis: blur reduction is missing because of the panel's 50/60 Hz rate. Nothing
  measured here proves it.
