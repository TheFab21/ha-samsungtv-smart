# Why the TV refuses expert picture settings over IP Control (-32002)

Scope: the `<x>Control` picture methods (`filmModeControl`, `hdmiBlackLevelControl`,
`localDimmingControl`, …). Their getters often answer, but their setters answer
`-32002` ("refused in the current state"). This note records **what decides
that**, so the integration can hide a setting the model lacks, mark one
unavailable in the current state, and surface a contextual refusal cleanly
instead of guessing.

## Evidence levels

- **T** — observed live on a TV.
- **S2** — read in a disassembled function body.
- **S1** — a symbol or string only.
- **C** — a static constant table.
- **H** — hypothesis.

Everything below is **S2/C at best** unless marked T. The first live results, on a
2024 Frame, are in `../QE55LS03DAUXXN/IPCONTROL_LIVE.md`. The rest comes from static
analysis of Tizen 10 firmware `T-PTMHDEUC-0100` (`avocd`, `libavoc.so`, the menu
enable/visibility checkers). The proprietary binaries and their disassembly are
**not** committed here. The per-model/per-state truth has to be confirmed with
`scripts/picture_probe.py` on a real TV.

## The decision chain

```
menu visibility checker -> menu enable checker -> libavoc (avoc_check_*) ->
D-Bus proxy -> avocd -> AVOC context + factory feature flags + .avoc.db
```

- `libavoc`'s `avoc_check_*` are thin wrappers; the real rules live in `avocd`.
- `avocd` returns **0** = disabled now, **1** = enabled, **2** = invisible,
  **-2** = invalid candidate index. The D-Bus handler's own boolean (often 1) is
  **not** that AVOC verdict — do not conflate them.
- A menu row can be hidden independently of the AVOC verdict, by a static flag or
  a separate checker.
- The IP Control server is a separate component: a `-32002` is **consistent**
  with these rules but not proven to map to them one-to-one, and the AVOC enum
  value is **not** the JSON-RPC argument.

## Two kinds of refusal

1. **Model-constant** — the model lacks the feature (a factory `featureconf`
   flag, panel type, chipset, TV year). AVOC tends to return **2 (invisible)**.
   The integration should **hide** these, not retry. Read the model identity live
   over IP Control (`getDeviceInformation` / `GetModelName` / `GetTVYear` /
   `GetPanelType` / `GetChipset`) — the integration already stores the model id
   (`CONF_IP_CONTROL_MODEL_ID`). The firmware's own per-model tables (e.g.
   `energy_factors_*.dat`, the factory calibration set) are hardware maps, not a
   feature-capability map, and are not needed for this.
2. **State-contextual** — present on the model but refused right now. AVOC returns
   **0**. Depends on: picture mode (P), source (S), game mode (G), eye-saver (E),
   HDR type, MultiView, PC mode, HFR, Auto Motion Plus state. This is the
   `-32002` the integration must treat as "unavailable now", recomputed as those
   inputs change — never latched.

## Per-setting conditions (S2 unless noted)

Column key: **Model** = constant gate (hide when false). **State** = contextual
gate. Many sub-predicates stay unresolved (unknown helpers) and are marked so.

| Setting (method) | Model gate | State gate | Notes |
|---|---|---|---|
| **film-mode** (`filmModeControl`) | hidden on Monitor / Ballie / some commercial variants | refused unless the signal timing is in a specific allow-list; blocked in PC mode and Game | the menu value is **`Auto`** (not `Auto1`/`Auto2`); earlier -32002 were from wrong values |
| **hdmi-black-level** (`hdmiBlackLevelControl`) | `hdmi_black_level_auto_supported` for the standard menu | HDMI source only; also DVI/DP/OPS on some sets; refused on the USB-C/DP Smart-Monitor input; final value gated on `memory/avoc/color_format` | |
| **digital-cleanview** (`digitalCleanViewControl`) | `setting.menuitem.noise_reduction_support` | blocked by Eye-Saver, Game, some picture modes, MEDIA source; needs AMP = Custom (T, 2024 Frame) | the menu calls it Noise Reduction |
| **local dimming / smart-led** (`localDimmingControl`) | `SysInfo 56 == 1`; returns 2 when 56==2 (OLED/no local dimming) | — | **absent on both Frames** (matches live -32002 on every Frame tested); UHD alone does not imply support |
| **auto-motion-plus** (`autoMotionPlusControl`) | `product.motion_plus_supported` | blocked by Eye-Saver, PC, Game, forced-off (incl. mirroring), FreeSync-Pro modes | AVOC `4` = Custom (confirmed by blur/judder logs); `0`=Off/`2`=Auto plausible, unconfirmed |
| **blur / judder** (AMP sub-sliders) | `SysInfo 258` (blur) / `judder_reduction_support` (judder) | need **AMP = Custom**; blocked by HFR, Eye-Saver, Game | numeric range over RPC unknown; the two sliders don't share the exact same truth |
| **led-clear-motion** | `led_clear_motion_supported` | needs AMP = Custom and `motion_plus_supported`; blocked by Eye-Saver, PC, Game, some MultiView modes | |
| **hdr-tone-mapping** (`HDRToneMappingControl`) | `ud_panel_supported` and not a License TV | standard branch needs **HDR content** and not MultiView/FreeSync-Pro | **hidden on the FHD 32" Frame** (no UHD panel); present on the 55" |
| **peak-brightness** (`peakBrightnessControl`) | `product.peak_brightness` / `FlagSupportPeakBrightness` | Eye-Saver forces Off; on Smart-Monitor needs HDR/FreeSync-Pro | HDR is **not** a universal precondition |
| **colorspace-mode** (`colorSpaceControl`) | `colorspace_supported` / `colorspace_mode_supported` | blocked by Eye-Saver, some wall/projector/mirroring states; sub-points need colorSpace = Custom | |
| **color-gamut** | `color_space.color_gamut_menu_diable` (sic), projector flag | needs HDR support + a CS-change condition; see analysis for the full predicate | |
| **org-gamma** (`gammaModeControl`) | `GammaRange<=0`, `hdr_support`, `ud_panel_supported` | candidates depend on HDR type; only `BT.1886` accepted in SDR (live, T) | a legacy `gamma` menu exists for FHD/non-HDR |

## How the integration should use this

Hold **three independent axes** plus the transport, as the static analysis itself
recommends:

1. **Model capability** — from the live model/panel/chipset/year. Hide a setting
   the model lacks; otherwise keep it.
2. **Menu visibility / state availability** — recompute on changes to source,
   picture mode, game, HDR, PC, HFR and AMP. Mark unavailable when a *known*
   predicate fails; when the predicate contains an unresolved helper, reflect
   uncertainty rather than claim it is complete.
3. **The RPC result is the final authority.** Never latch a single `-32002` into
   "unsupported"; cache a refusal only for the exact
   state+firmware+method+value tuple and drop it when the state changes. No
   background write-probing. Never change picture mode / HDR / source just to
   make a setting writable.

Offer only **proven** value enums: an AVOC enum is not a JSON-RPC argument, so the
accepted values must come from `scripts/picture_probe.py` on a real TV, per state.
`ip_settings.py` already does most of this (reads only in normal viewing,
surfaces a contextual refusal as `SamsungIPControlModeLockedError`, does not
latch).

## Live results so far (T)

On a QE55LS03DAUXXN, fourteen runs (`../QE55LS03DAUXXN/IPCONTROL_LIVE.md`):

- Colour space takes `Auto`, `Native` and `Custom` in SDR and HDR.
- HDR tone mapping takes `Static` and `Active` with HDR content only.
- Auto Motion Plus takes `Off`, `Auto` and `Custom` only once **Quick Media Switching**
  (QMS) is off for the input. With it on, `Auto` and `Custom` are refused.
- Digital Clean View, blur reduction, judder reduction and LED Clear Motion are written
  only with Auto Motion Plus on `Custom`, as the table above says.
- Film Mode stayed refused in every state tried, always with a progressive signal. Its
  help text in `libpicture-provider.so` (S1) names broadcast and HDMI 1080i as inputs.
- Local dimming and peak brightness are refused on the three standard Frames measured
  (2024, 2025, 2026). Both rows depend on a factory flag of the model. One column of
  `energy_factors_*.dat` looks like the number of dimming zones (H): 504 for a 55" QN90D,
  100 for a 55" Q80D, 20 to 24 for the Frame Pro, 2 for a 55" LS03D, 1 for a 32" LS03C.

## Model flags, read from the TV (T)

The MobileBFF channel reads factory flags over the local network:
`get.system.info.bool` / `.int` with `params.key` = `com.samsung/featureconf/<name>`, and
`get.systemInfo.getValue.int` with a numbered key. Read on three Frames:

| Flag | QE32LS03CBUXXN (2023) | QE55LS03DAUXXN (2024) | GQ55LS03HAUXZG (2026) |
|---|---|---|---|
| `product.tv_year` | 23 | 24 | 26 |
| `ud_panel_supported` | false | true | true |
| `hdr_support` | true | true | true |
| key 56, local dimming | 0 | 0 | 0 |
| `micro_dimming_type` | 2 | 5 | 5 |
| `product.peak_brightness` | false | false | false |
| `hdr.auto_remastering_support` | false | false | true |
| `hdmi.quick_media_switching_support` | false | true | true |
| `product.motion_plus_supported` | true | true | true |
| `led_clear_motion_supported` | true | true | true |
| `setting.menuitem.judder_reduction_support` | true | true | true |
| `setting.menuitem.noise_reduction_support` | false | false | false |
| `color_space_supported`, `color_space_mode_supported` | true | true | true |
| `hdmi_black_level_auto_supported` | true | true | true |

- They explain what the 2024 Frame refuses: no local dimming, no peak brightness, no
  automatic HDR remastering.
- **False is not proof of absence.** `noise_reduction_support` is false on the 2024 Frame,
  which takes the setting, and on the 2026 Frame, which takes it too. A key read with the
  wrong type answers `0` or `false` too, with the same success code. So the integration
  uses the flags for diagnostics and error texts, not to hide entities.

The Frames also differ in what they take: see `../QE55LS03DAUXXN/IPCONTROL_LIVE.md`,
`../QE32LS03CBUXXN/IPCONTROL_LIVE.md` and `../GQ55LS03HAUXZG/IPCONTROL_LIVE.md`.

## Quick Media Switching

QMS in the firmware (S2): `get_disable_text()` in `libpicture-provider.so` supplies the
message shown for a greyed picture setting and returns "This feature isn't available
when using Quick Media Switching" when QMS is on. That text is not specific to the
setting, so it does not prove the cause. The menu key is
`menu/system/quick-media-switching` (0 off, 1 on) and `avocd` keeps it per input. No IP
Control method for it was found, so the integration can neither read nor change it.

Still missing: Film Mode with an interlaced signal; local dimming on a TV with dimming
zones (Neo QLED, Q80, Frame Pro); the 2023 QE32LS03C (FHD).
