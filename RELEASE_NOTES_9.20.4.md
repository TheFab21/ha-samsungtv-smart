# Release notes — 9.20.4

If this project is useful to you, you can support its development:

# <a href="https://buymeacoffee.com/thefab21" target="_blank"><img src="https://cdn.buymeacoffee.com/buttons/v2/default-black.png" alt="Buy Me A Coffee" height="41" width="174"></a>

Gathers the 9.19.1 → 9.20.3 pre-releases. If you are coming from 9.19.0, this is everything that changed.

### ✨ New
* **Soundbar sound modes, without SmartThings.** On a TV with a soundbar on HDMI ARC, `select.<tv>_sound_mode_ip_control` offers the six soundbar modes (Standard, 3D Surround, DTS Virtual:X, Bass Boost, Game, Adaptive) as soon as the TV reports one of them. Modes the select has learned are now kept after a restart or reload, so automations using them keep working. Thanks @kevbodavidson for the report in #555. (#556)

### 🐛 Fixes
* **Slideshow: Art Store categories with a plain number.** A category such as `1921`, as a 2022 Frame names it, was sent as `MY-C1921`. It is now sent as it is. Thanks @MrB-AU for the report in #559. (#560)
* **Slideshow: "Purchased / Store artworks" removed.** This choice pointed to the TV's "recently shown" list, and the TV refused it. To play an Art Store collection, type its id in **Category**. (#560)
* **Slideshow: clearer refusals.** When the TV answers `INVALID_PARAMETER (-7)`, the log now gives the two possible reasons: an interval this TV does not offer, or an empty or unknown category. (#560)
* **Orientation sensor.** `sensor.<tv>_art_orientation` now uses the value the TV announces when it is rotated, instead of only asking for it in Art Mode. Idea from @goarano in #528. (#558)

### 📚 Documentation
* **New how-tos in the [automations cookbook](https://github.com/TheFab21/ha-samsungtv-smart/blob/9.20.4/Frame_Art_Automations.md#how-do-i)**, with a "How do I…?" index: Art Mode when someone is home, Art Mode while music plays, day and night brightness, keeping the gallery up to date, two Frames. The random artwork button can also draw from your own selection. (#561)
* **A complete Frame dashboard to copy**, [`lovelace-sections.yaml`](https://github.com/TheFab21/ha-samsungtv-smart/blob/9.20.4/examples/frame_art/lovelace-sections.yaml). (#554, #561)
* **App list, key codes, key chaining and SmartThings pages rewritten** for the current integration. Playing a YouTube video from Home Assistant is now documented. (#557)
* **Examples that could not work are fixed**, see below. (#554, #561)

### ⚠️ If you copied our examples
Copy these again, the previous versions did not work:
* the **gallery template sensors** ("Frame Art Personal / Store / Favorites Gallery"), which stayed empty;
* the **random artwork scripts** from `scripts.yaml`;
* the **AI-chosen matte** script, if it still gives LLM Vision a path to `current.jpg`;
* the **Adaptive Brightness**, **Random on Motion** and **thumbnail download report** automations.

An automation that uses slideshow category `8` should move to `2` (My Photos), `4` (Favourites) or an Art Store collection id.

### 🧪 Feedback welcome
These could not be tried on the hardware concerned: the soundbar modes (#555), Art Store collections on a 2022 Frame (#559), and rotation outside Art Mode (#528). If you have one of these, tell us there how it goes.

**Full Changelog**: https://github.com/TheFab21/ha-samsungtv-smart/compare/9.19.0...9.20.4
