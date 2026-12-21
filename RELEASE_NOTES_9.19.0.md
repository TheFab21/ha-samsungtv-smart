# Release notes — 9.19.0

If this project is useful to you, you can support its development:

# <a href="https://buymeacoffee.com/thefab21" target="_blank"><img src="https://cdn.buymeacoffee.com/buttons/v2/default-black.png" alt="Buy Me A Coffee" height="41" width="174"></a>

Stable release that gathers the 9.17.1 → 9.18.8 pre-releases. If you are coming from 9.17.0, this is everything that changed.

### ✨ New
* **Ambient light level sensor, local.** The Frame's ambient light sensor is now read over the local network, with no SmartThings. It updates as soon as the TV pushes a new value. The level runs from about 0 (dark room) to 10 (bright room); it is a level, not lux. Enabled by default, as a diagnostic entity. (#545, #546, #547)
* **Browser: the home page when the URL can't be passed.** `media_player.play_media` with `media_content_type: browser` loads a URL only through IP Control on current TVs. Without IP Control, or when the TV refuses it (some 2025 Tizen 10 sets, #525), the browser now opens on its home page instead of doing nothing, and a notification says why. The README now explains `browser` (opens a web page) versus `url` (plays a media file). (#550)

### 🐛 Fixes
* **Power-off.** When the TV accepted an IP Control power-off but stopped answering while going to standby, the integration could send `KEY_POWER` as a fallback, which switched a Frame back on. It now re-checks the TV's state first and only sends `KEY_POWER` if the TV clearly reports that it is still on. Thanks @BBungalow for the report in #542. (#543)
* **`art_upload` matte check.** A `matte_id` copied from the TV in upper case (`NONE`, `SHADOWBOX_POLAR`, as the Frame Art sensor shows it) was refused as "not valid on this TV". It is now compared case-insensitively. (#551)
* **SmartThings usage.** The power and energy sensors now reuse the media player's SmartThings read of the same TV instead of reading it a second time: one cloud call less per cycle per TV. (#552)
* **Logs.** A single IP Control `-32002` refusal on the state read, cleared at the next cycle, is now logged at debug. From the second refusal in a row it is still a warning. (#553)
* **Docs.** The Art Mode brightness scale is 0–10, not 1–10, in the action descriptions. (#549)

### 🌍 Translations
* **Actions and their options translated** in French, Spanish and Italian. By @mountaa (#538, #539, #541), with follow-up fixes for consistency (#540, #544): in French, the matte select is now "Type de passe-partout" / "Couleur du passe-partout"; in Italian, the Frame Art sensor is "Arte Frame".
* **Bulgarian** name for the ambient light sensor. By @rudizl (#548)

### 🧹 Housekeeping
* Removed an old, unused copy of the UPnP client (`upnp.py`). No behaviour change. (#552)
* Dependency updates. (#536, #537)

## New Contributors
* @mountaa made their first contribution in https://github.com/TheFab21/ha-samsungtv-smart/pull/538

**Full Changelog**: https://github.com/TheFab21/ha-samsungtv-smart/compare/9.17.0...9.19.0
