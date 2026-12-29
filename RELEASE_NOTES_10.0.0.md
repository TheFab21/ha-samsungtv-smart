# Release notes — 10.0.0

If this project is useful to you, you can support its development:

# <a href="https://buymeacoffee.com/thefab21" target="_blank"><img src="https://cdn.buymeacoffee.com/buttons/v2/default-black.png" alt="Buy Me A Coffee" height="41" width="174"></a>

Stable release that gathers the 10.0.0-beta.1 → beta.15 pre-releases. If you are coming from 9.20.4, this is everything that changed.

### ⚠️ Before you update
Nothing to reconfigure, and entity ids do not change. Three things can affect an automation:
* **HDMI inputs on a Frame.** Without SmartThings and without a configured Source list, the inputs now appear under the names the TV gives them. If an input has the same name as an app, the current source gets its port: `Apple TV` becomes `Apple TV (HDMI4)`. For an automation, use the port id (`HDMI4`) or configure the Source list.
* **Mattes.** The matte selects now show `unknown` until the TV has been read, instead of `none` / `polar`.
* **`art_select_image`** now returns an error when the TV refuses the artwork. It used to report success.

### ✨ New
* **More picture settings over IP Control**: color space, noise reduction, blur reduction, judder reduction, LED Clear Motion and local dimming. They are disabled by default and work in normal viewing only. All but color space and local dimming need Auto Motion Plus on **Custom**. (#562)
* **Picture size** as a local quick setting, while the TV offers a choice. (#563)
* **HDMI inputs under their own names on a Frame**, without SmartThings. By @bsteinert (#575, #583)
* **Refusals that say why.** When the TV refuses a picture setting with `-32002`, the error now says what to check: Quick Media Switching, Game Mode, the PC input type, Auto Motion Plus on Custom, or HDR content. (#562, #563, #565, #566, #580)
* **Diagnostics say what the model has**: dimming zones, UHD panel, HDR, Quick Media Switching and more. (#565)

### 🐛 Fixes
* **Pairing failed on some TVs** although Allow was pressed, because the TV sends other messages before its answer. Seen on a 2020 Q95T. Thanks @ronslotema for the report and the fix idea in #582. (#584)
* **Wrong artwork picture.** When a thumbnail was slow to arrive, Home Assistant kept showing the previous artwork, and could describe the new one from that picture. It now waits for the right thumbnail and retries. (#569)
* **Art settings after a restart.** The motion timer, motion sensitivity, brightness sensor and matte selects keep their values when Home Assistant restarts outside Art Mode, and the TV's art app is no longer asked when it cannot answer. (#567, #568)
* **Gallery card: the real result.** The card said "Action executed" even when the TV had not answered or had refused. It now shows the error, or the id of the artwork on success. Thanks @Bastian007 for the report in #572. (#573, #574)
* **Gallery card: `default_folder`** is respected when the folder sensor starts empty. By @tshow (#570)
* **Art Mode** no longer reads "off" after a failed query. By @tshow (#571)
* **HDR tone mapping** no longer stays unknown on Frames. (#562)
* **Quick settings** follow a change made over IP Control, and come back after the TV greys them out. (#563, #564)

### 🌍 Translations
* **Every entity and option is translated in all 36 languages.** Picture settings use the names of the TV's own menu where it has them. Setup screens and actions are still in English in 27 of them. No native speaker has reviewed these texts yet: corrections are welcome. (#565)

### 🧪 Feedback welcome
* **Local dimming has never been tried on a TV.** If you have a Neo QLED or a Frame Pro, tell us whether Low, Standard and High work.
* **HDMI input names** were measured on one 2026 Frame only.

### 📚 Notes and housekeeping
* Measurements of what a 2023, a 2024 and a 2026 Frame accept over IP Control. 2026 Frame by @bsteinert (#576)
* Development tools updated. (#577, #579)

## New Contributors
* @tshow made their first contribution in https://github.com/TheFab21/ha-samsungtv-smart/pull/570

**Full Changelog**: https://github.com/TheFab21/ha-samsungtv-smart/compare/9.20.4...10.0.0
