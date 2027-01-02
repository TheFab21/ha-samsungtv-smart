# SamsungTV Smart and Art Mode

[![Marketplace](https://img.shields.io/badge/Marketplace-Custom-orange.svg)](https://www.home-assistant.io/integrations/marketplace/)
[![Version](https://img.shields.io/github/v/release/TheFab21/ha-samsungtv-smart?style=flat&color=blue)](https://github.com/TheFab21/ha-samsungtv-smart/releases/latest)
[![HA Version](https://img.shields.io/badge/Home%20Assistant-%3E%3D2025.6.0-green.svg)](https://www.home-assistant.io)
[![License: LGPL v2.1](https://img.shields.io/badge/License-LGPL%20v2.1-yellow.svg)](https://www.gnu.org/licenses/lgpl-2.1)
[![Tests](https://img.shields.io/github/actions/workflow/status/TheFab21/ha-samsungtv-smart/tests.yaml?branch=master&label=tests)](https://github.com/TheFab21/ha-samsungtv-smart/actions/workflows/tests.yaml)

A custom integration for Home Assistant to control Samsung Smart TVs (Tizen OS), based on the excellent work of [ollo69/ha-samsungtv-smart](https://github.com/ollo69/ha-samsungtv-smart).

Installed through the Home Assistant **Marketplace** as a **custom repository** (it is not in the default catalogue) — see [Installation](#installation) for the setup, or use this button:

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=TheFab21&repository=ha-samsungtv-smart&category=integration)

(The Marketplace replaced HACS in Home Assistant 2026.11; on older versions it is still HACS.)

> [!WARNING]
> **9.6.0 — breaking change for Frame owners.** Frame Art pictures moved out of
> `/config/www/frame_art/`, which Home Assistant served to anyone without login.
> Cameras, cards, `folder` sensors or automations you set up on the old path or
> on `/local/frame_art/...` must be updated. See
> [RELEASE_NOTES_9.6.0.md](RELEASE_NOTES_9.6.0.md) for the checklist.

If this project is useful to you, you can support its development:

<a href="https://buymeacoffee.com/thefab21" target="_blank"><img src="https://cdn.buymeacoffee.com/buttons/v2/default-black.png" alt="Buy Me A Coffee" height="41" width="174"></a>

**What this fork adds.** It began as a handful of Frame TV fixes and grew a
second control channel. Next to the WebSocket and SmartThings paths it now
speaks Samsung's local **IP Control** (JSON-RPC), so power, input, volume,
picture calibration, speaker output and a reboot button work without the
cloud — on 2020+ sets and on older ones, which use a different port that is
tried automatically.

Since 9.0 it also uses the TV's own **quick-settings channel**, the local one
Samsung's SmartThings app talks to, which needs no pairing. Over it the
picture mode list of the current input, the sound mode and ten quick settings
are read and set locally, inputs and home-screen apps are opened locally, and
the media player shows the icon of the app on screen. With IP Control
alongside, **a Frame works day to day without SmartThings** — useful now that
SmartThings API access is a paid plan.

On a **Frame** it adds Art Mode proper: browse and upload artwork, mattes,
slideshow, brightness and colour temperature, a gallery card and an upload
card, uploads re-encoded to suit the panel — and optional **artwork
identification**, which tells you the title, artist and date of what is on
your wall, in five languages.

Everywhere: **OAuth2** for SmartThings (or a token, or your existing
SmartThings integration), a self-healing art WebSocket, and per-TV polling
you can tune.

---

## Table of Contents

- [Features](#features)
- [Requirements](#requirements)
- [Migrating from ollo69](#migrating-from-ollo69ha-samsungtv-smart)
- [Installation](#installation)
- [Configuration](#configuration)
  - [SmartThings Authentication](#smartthings-authentication)
  - [Integration Setup](#integration-setup)
  - [Options](#options)
  - [Reconfigure](#reconfigure)
- [Entities](#entities)
  - [Detecting Art Mode vs. watching TV](#detecting-art-mode-vs-watching-tv)
- [Services](#services)
  - [Standard TV Services](#standard-tv-services)
  - [Driving the TV like a remote (D-pad, Home, Back…)](#driving-the-tv-like-a-remote-d-pad-home-back)
  - [Frame Art Services](#frame-art-services)
- [Frame Art Mode](#frame-art-mode)
  - [What happens to your image](#what-happens-to-your-image)
  - [Thumbnail Downloads](#thumbnail-downloads)
  - [Artwork Identification](#artwork-identification)
- [Automations & Tips](#automations--tips)
- [Troubleshooting](#troubleshooting)
  - [Integration not appearing in Add Integration](#integration-not-appearing-in-add-integration)
  - [Power off only switches Art Mode (Frame 2024+)](#power-off-only-switches-art-mode-frame-2024)
  - [Art Mode won't turn on from standby (some 2020 Frames)](#art-mode-wont-turn-on-from-standby-some-2020-frames)
  - [Art Mode said ON but the screen stayed dark](#art-mode-said-on-but-the-screen-stayed-dark)
  - [SmartThings stops working: "Forbidden"](#smartthings-stops-working-forbidden-in-the-log)
  - [Picture mode with AI Mode on](#picture-mode-with-ai-mode-on)
  - [Picture mode does not change the TV at all](#picture-mode-does-not-change-the-tv-at-all)
  - [Art Mode no longer toggles, even with the TV's own remote](#art-mode-no-longer-toggles-even-with-the-tvs-own-remote)
  - [IP Control reports Art Mode "on" when it isn't](#ip-control-reports-art-mode-on-when-it-isnt)
- [Development](#development)
- [Credits](#credits)

---

## Features

- Full Samsung Smart TV (Tizen OS) control via WebSocket
- Power on/off, volume, source selection, app launching
- **Local quick settings, no cloud** — picture mode (the real per-input list, FILMMAKER MODE included), sound mode and ten quick-setting selects, read and set over the TV's local quick-settings channel; a change made with the remote shows within a second
- **Local inputs and apps** — inputs switch locally, the apps on the TV's home screen fill the source list and open locally, and the media player shows the icon of the app on screen
- **Source `select` entity** mirroring the media player's source list (the Home Assistant mobile app's media dialog shows only the current source)
- **IP Control (local JSON-RPC)** — power, input, channel number, absolute volume, picture calibration, speaker output, reboot and expert picture settings without SmartThings; 2019-and-earlier sets on their older port are tried automatically
- SmartThings integration for enhanced status polling (channel info, picture mode, sound mode…)
- Background Philips Hue Sync start/stop control on supported Samsung TVs
- **Two SmartThings authentication methods** (both need a paid SmartThings API plan): OAuth2, or a link to the existing SmartThings integration
- **Samsung Frame TV Art Mode** — full artwork management via a dedicated async API
- **Self-healing Art WebSocket** — auto-reconnect + a zombie-channel circuit breaker fix the long-standing "Art Mode turns off randomly, needs a reload" problem
- **Artwork identification (opt-in)** — reverse image search (Google Vision) confirmed by an LLM (Claude / OpenAI / Gemini) shows the title, artist, date and bio of the art on your Frame, in 5 languages
- New dedicated entities: Art Mode switch and Frame Art sensor
- **Picture mode control** — `select` entity fed locally by the TV first, then SmartThings, then IP Control
- **Power and energy sensors** (SmartThings) that fill the Energy dashboard correctly, including on TVs that report energy only per report window
- **Audio output selection** — `select` entity for TV speaker / external / **Q-Symphony** when a compatible Samsung soundbar is paired
- **Improved source detection** — REST fallback for Frame 2024 TVs where `supportedInputSources` returns empty; supports custom source names
- **App name resolution** — unknown SmartThings app IDs are parsed and resolved to display names
- Improved WebSocket connection stability — prevents zombie connections and saturation
- Wake-on-LAN support
- Channel and app list management
- Logo fetching for apps and sources
- `folder-gallery-card` Lovelace card bundled — no manual installation required
- `samsung-art-upload-card` Lovelace card bundled — pick an image on any device (phone, laptop) and push it straight to the Frame in one tap
- **Uploads are prepared for the panel** — baseline JPEG, fitted to your screen resolution (8K and portrait included), EXIF rotation applied, **HEIC/HEIF from iPhone accepted**, and never switching the TV away from what you are watching

---

## Requirements

- Home Assistant **≥ 2025.6.0**
- Python packages (installed automatically): `websocket-client`, `wakeonlan`, `aiofiles`, `casttube`, `Pillow`, `pysmartthings>=6.0`
- For Artwork Identification (optional): a Google Cloud Vision API key and an LLM API key (Anthropic, OpenAI or Gemini)
- A Samsung Smart TV running **Tizen OS** (2016+), reachable on the local network
- **Not supported: 2014 H-series and 2015 J-series TVs, and anything older**
  (the series letter follows the size in the model name, e.g. UE40**H**7000,
  UE55**J**6200). They have no WebSocket API on ports 8001/8002: their remote
  protocol is an older, encrypted one, paired with a PIN shown on screen,
  which this integration does not speak (some J models already run Tizen, but
  use that same protocol). SmartThings does not cover them either. Use Home
  Assistant's built-in
  [Samsung Smart TV](https://www.home-assistant.io/integrations/samsungtv/)
  integration instead, which supports their encrypted pairing.
- **Home Assistant and the TV on the same subnet / VLAN.** Samsung's local WebSocket pairing (ports **8001/8002**) generally does **not** work across subnets or VLANs, *even when the ports are reachable and routed*. If HA and the TV must stay on separate networks, you need SNAT / IP masquerading so the TV sees the traffic as coming from a local address — see [Troubleshooting](#setup-wizard-loops-forever--mschanneltimeout-on-8002--mschannelunauthorized-on-8001).
- For SmartThings features (optional): a Samsung account, a SmartThings-registered TV, and — from 4 November 2026, with keys deactivated on 15 December 2026 without one — a paid SmartThings **API plan**. Everything local works without it; see [SmartThings Authentication](#smartthings-authentication)

---

## Migrating from ollo69/ha-samsungtv-smart

This fork is a drop-in replacement for ollo69's integration. Migration is straightforward and preserves entity IDs, automations, and all existing configuration.

### Before you start

- Note down your custom **source list**, **app list**, and **channel list** for each TV: Settings → Integrations → SamsungTV Smart → Configure
- Have your **SmartThings credentials** ready (API key or OAuth token)
- Optionally, install [Spook](https://github.com/frenck/spook) — it will flag any broken entity references after migration, saving you a lot of manual checking

### Migration steps

1. **Remove ollo69's integration** for each TV via Settings → Integrations → SamsungTV Smart → Delete. Do not rename or remove any entities beforehand.

2. **Uninstall ollo69** — in the **Marketplace** (Settings → Marketplace → Installed; on HA before 2026.11, HACS → Integrations), find the ollo69 integration and remove it. Then **verify** that the `samsungtv_smart` folder is gone from your `config/custom_components/` directory (use File Editor or SSH). If it still exists, delete it manually.

   > ⚠️ This step is critical: when migrating between two integrations sharing the same domain (`samsungtv_smart`), the store can sometimes remove the newly installed files when uninstalling the old one. Always confirm the folder is absent before reinstalling.

3. **Restart Home Assistant** before proceeding. This ensures the old domain is fully cleared from HA's internal registry.

4. **Install this fork** via the Marketplace (add `TheFab21/ha-samsungtv-smart` as a custom repository, see [Installation](#installation)), then restart Home Assistant again.

5. **Verify files are on disk** before trying to add the integration:
   ```bash
   ls /config/custom_components/samsungtv_smart/
   ```
   If the folder is missing or empty despite the store showing the integration as "Downloaded", redownload it (Marketplace: open the entry → ⋮ → **Redownload**; HACS: 3-dot menu → **Redownload**) to force a fresh install.

6. **Add each TV** using the badge below or via Settings → Devices & Services → + Add Integration → search **SamsungTV Smart**. Use the **exact same device name** as before — this preserves your entity IDs (e.g. `media_player.living_room_tv`).

7. **Choose how to connect**: **Local only (no SmartThings)** needs no account. SmartThings (OAuth2, or a link to the SmartThings integration) needs a paid SmartThings API plan, and ollo69's Personal Access Token is no longer accepted (see [SmartThings Authentication](#smartthings-authentication)).

8. **Restore your source, app, and channel lists** via Settings → Integrations → SamsungTV Smart → Configure for each TV. The format is identical to ollo69.

9. If any entity ID got a `_2` suffix, rename it back via Settings → Entities.

### Key differences from ollo69

- **Art Mode**: use the dedicated `switch.<tv_name>_art_mode` entity to toggle Art Mode instead of the `set_art_mode` service. The switch is more reliable and works consistently across all Frame TV models, including multi-TV setups.
- **Picture mode**: a new `select.<tv_name>_picture_mode` entity is available. If you had automations calling `samsungtv_smart.select_picture_mode`, they continue to work.
- **SmartThings authentication**: OAuth2 or a link to the SmartThings integration. Personal Access Tokens are no longer supported (since 9.13.0).
- **Frame 2024 TVs**: source list and picture mode detection are fixed via REST fallbacks — no manual workarounds needed.

---

## Installation

### Marketplace (recommended)

Home Assistant **2026.11** folded HACS into the core as the built-in **Marketplace** (Settings → Marketplace). This integration is a **custom repository** — it is not in the default catalogue, so it has to be added once.

The quickest way is this button: it opens this repository in your own Home Assistant's Marketplace, through [My Home Assistant](https://my.home-assistant.io/).

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=TheFab21&repository=ha-samsungtv-smart&category=integration)

Or by hand:

1. Go to **Settings → Marketplace**
2. Top right: **Add from link** (the ⋮ menu is for *Download source* / *Dismiss new repositories*, not for adding)
3. Enter `TheFab21/ha-samsungtv-smart` (or the full `https://github.com/TheFab21/ha-samsungtv-smart`) and select **Add**. The first time, you'll approve a GitHub device sign-in — custom repositories need it (the catalogue does not).
4. Open the **SamsungTV Smart** entry, **Download** it, and restart Home Assistant

> On Home Assistant **before 2026.11**, HACS is still used: **HACS → Integrations → ⋮ (top right) → Custom repositories**, add `https://github.com/TheFab21/ha-samsungtv-smart` as category **Integration**, install, and restart. Existing HACS installs migrate to the Marketplace automatically on first start after updating to 2026.11. With HACS, this button does the adding for you:
>
> [![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=TheFab21&repository=ha-samsungtv-smart&category=integration)


### Manual

1. Download or clone this repository.
2. Copy the `samsungtv_smart` folder into your Home Assistant `custom_components` directory:

   ```
   config/
   └── custom_components/
       └── samsungtv_smart/
   ```

3. Restart Home Assistant.

---

## Configuration

### SmartThings Authentication

> ⚠️ **SmartThings API access becomes paid.** Samsung's paid SmartThings
> **API** plans launch on **4 November 2026**: a **Developer Plan** for
> individuals — available in **some countries only** at launch, the list not yet
> published — and a **Business Plan** for partners. It applies to **any**
> third-party client, Home Assistant included — the core SmartThings integration
> shipped with Home Assistant documents the same change. Samsung's own
> SmartThings app stays free.
>
> The timeline Samsung sent to developers:
>
> | from | without a plan |
> |---|---|
> | **4 November 2026** | You can no longer **create or edit** an API Access App — so no new OAuth2 setup (Step 1 below). Integrations already installed keep working. |
> | **15 December 2026** | Access "may be limited, paused, or discontinued": **active API keys are deactivated** and calls are paused at Samsung's gateway, for the app owner and for anyone the app is shared with. |
>
> These dates apply in every country, including where the Developer Plan is not
> offered yet. A **Personal Access Token is no way around it**: it expired after
> 24 hours, and since 9.13.0 the integration no longer accepts one (an entry
> still on a PAT runs local only and shows a repair, see below). Prices,
> quotas and availability are Samsung's to change, so check
> [Samsung's announcement](https://blog.smartthings.com/smartthings-updates/a-new-enhanced-smartthings-api-experience/)
> and the SmartThings Developer Center rather than trusting this paragraph.
>
> **If you do not take a plan**, switch each TV to local only before or after
> 15 December: **Reconfigure → Authentication → No SmartThings (local only)**,
> and set *Power On Method* to Wake-on-LAN or IP Control. Entities, history and
> automations are kept. If you leave SmartThings configured, the integration
> notices the refusals, slows its polling and raises a notification — worded for
> the whole account when every TV is refused at once (see
> [SmartThings stops working](#smartthings-stops-working-forbidden-in-the-log)).
>
> **What this means for this integration.** All of its SmartThings features
> (picture mode, channel and app info, sound mode, power metering, Hue Sync)
> call the SmartThings API **under your own Samsung account**, so they fall
> under your plan, not the project's.
>
> **What keeps working without SmartThings at all.** Everything local, which is
> most of it: power on/off, apps, sources, keys, volume, and the **entire Frame
> Art Mode** go over the local WebSocket and IP Control paths. SmartThings is a
> secondary enrichment and status layer, plus a last resort when local state is
> unavailable. If you decide not to subscribe, leave SmartThings unconfigured
> and the integration still does its main job — you lose the cloud-only values
> listed above, and **SmartThings as a wake method**, so set *Power On Method*
> to Wake-on-LAN or IP Control instead (see
> [Options](#options)).
>
> **Zigbee is not a way out.** Samsung's announcement lists it as something the
> paid tiers *give you*, not something outside them: the API "gives access to
> our multi-protocol ecosystem (Matter, Cloud-to-Cloud, **Zigbee**, Z-Wave)".
> What escapes the fee is not a protocol, it is **not going through the
> SmartThings API at all**.
>
> For a TV this is moot — a TV is not a Zigbee device, and this integration
> reaches it over the local WebSocket, IP Control and Wake-on-LAN. It matters
> if you use a **TV as a SmartThings hub**: 2023 and later Samsung sets carry
> Zigbee/Thread radios, and anything paired to one is reachable from Home
> Assistant only through the cloud API, so those devices now sit behind the
> plan. Home Assistant's own SmartThings page gives the same answer we would —
> "subscribe to Samsung's Personal Plan **or migrate your devices (like local
> Zigbee/Z-Wave devices)**". Migrating means re-pairing them to a local
> coordinator in Home Assistant (ZHA or Zigbee2MQTT with a USB dongle), after
> which they are local, free and faster — at the cost of re-pairing each one
> and losing them from the SmartThings app.
>
> **Keeping the call volume down if you do subscribe.** Every SmartThings call
> counts against the plan, and the integration polls on two separate cadences:
>
> - **SmartThings interval when on** (0 or 5–600 s, default 30) — one status
>   call per interval while the TV is on: at 30 s that is 120 calls an hour of
>   viewing, plus about one refresh command a minute. **0** asks SmartThings
>   only once at each power-on (source, picture and sound mode lists and values
>   are read then) and skips the refresh command: a handful of calls a day
>   instead of thousands. Leaving Art Mode counts as a power-on, and a failed
>   read is retried after 30 s, then with a pause that doubles up to 10 minutes
>   until one succeeds. The trade-off: a picture
>   mode, sound mode or input changed with the remote or another app while the
>   TV is on shows up at the next power-on; power, volume and input keep coming
>   from the local channels. The power-on is noticed by the local WebSocket, so
>   keep a value above 0 if it cannot reach your TV.
> - **SmartThings interval when off** (0 or 30–3600 s, default 300) — a
>   keepalive while the TV is off. **A Frame showing art counts as off**, so
>   this cadence usually runs most of the day. At 300 s it is 288 calls a day
>   per TV; at 30 s (the fixed value before 9.8.0) it was 2,880 a day, about
>   86,000 a month per TV, which on its own nearly fills a 100,000-calls-a-month
>   plan. **0** stops polling while the TV is off: power-on is then detected
>   by the local WebSocket only, so keep a value above 0 if the WebSocket
>   cannot reach your TV and SmartThings is what notices it turning on.
>
> A rough monthly budget per TV is
> `30 × ((24 − hours on) × 3,600 / off interval + hours on × (3,600 / on interval + 60))`
> — with the defaults and 4 hours on a day, about 29,000 calls. With the
> interval when on at **0** the `hours on` term becomes one call per power-on:
> on 0 and off 300 is about 7,300 calls a month, both at 0 a few dozen.
> Separate SmartThings child sensors (the Frame light sensor) and the power
> sensors follow the same two intervals. Since 9.19.0 the power sensors reuse
> the media player's status read of the TV instead of making their own, so
> they add no call while the TV is on.
>
> **Use ST status info** and **Use ST channel info** decide whether the polled
> data is *used*, not whether SmartThings is *called*: turning them off does
> not reduce the call volume. Use the two intervals for that, or **Reconfigure
> → Authentication → No SmartThings (local only)** for no cloud calls at all.

Three methods are available. Choose **one**.

---

#### Option 1 — OAuth2 (Recommended)

This method authenticates via your Samsung account. Tokens are refreshed automatically.

> **Prerequisite — My Home Assistant.** The redirect URI below
> (`https://my.home-assistant.io/redirect/oauth`) is a **relay**, not a page on
> your server: after you authorise, your browser goes to my.home-assistant.io,
> which sends you back to *your* instance using the URL registered there. So
> before starting:
>
> - the **My Home Assistant** integration must be enabled (it is part of
>   `default_config`, but not of a stripped-down `configuration.yaml`);
> - **Settings → System → Network** must have your instance URL set;
> - <https://my.home-assistant.io> must have the same URL under *My Home
>   Assistant Instance URL*, including scheme and port
>   (e.g. `http://192.168.1.50:8123`).
>
> If any of these is missing, clicking **Authorize** ends on a **404: Not
> found** ([#204](https://github.com/TheFab21/ha-samsungtv-smart/issues/204)) —
> the authorisation itself succeeded, the way back did not. This bites Docker
> installs in particular, where no external URL is configured by default.
>
> ⚠️ **Do not replace the hostname with your own.** `https://my.home-assistant.io/redirect/oauth`
> works as a whole; `https://your-ha.example.com/redirect/oauth` gives a 404,
> because `/redirect/oauth` is a route on the relay, not on your server.

**Prefer not to use My Home Assistant?** You can point SmartThings at your own
instance instead — Home Assistant uses this form automatically when My Home
Assistant is not in use. Register this redirect URI instead of the one above:

```text
https://your-ha.example.com/auth/external/callback
```

`/auth/external/callback` is the route Home Assistant genuinely serves. Set the
same URL as your external URL under **Settings → System → Network**. This keeps
the callback on your own domain, with no third-party hop — it does require your
instance to be reachable over HTTPS at that address.

**Step 1 — Create a SmartThings OAuth App (one time)**

> ⚠️ **Since 4 November 2026 this step requires a paid SmartThings API plan.**
> Without one, the CLI stops with *"Creating or modifying a Smart App requires
> a paid plan"*, and nothing in this integration can get around it (see
> [SmartThings Authentication](#smartthings-authentication)). If you don't want
> a plan, skip SmartThings entirely: choose **Local only (no SmartThings)** when
> you add the TV (or **No SmartThings (local only)** under Reconfigure) and
> pair IP Control. Everything except power metering and the light sensor works
> locally.

> ⚠️ The SmartThings Developer Portal web UI no longer supports creating OAuth apps. Use the SmartThings CLI instead.

1. Install the [SmartThings CLI](https://github.com/SmartThingsCommunity/smartthings-cli).
2. Run `smartthings apps:create` and follow the interactive prompts:
   - **Display Name**: `Home Assistant Samsung TV`
   - **Description**: `For Home Assistant integration of Samsung The Frame TV`
   - **Icon Image URL**: leave blank
   - **Target URL**: leave blank
   - **Scopes**: select `r:devices:*` and `x:devices:*`
   - **Redirect URI**: `https://my.home-assistant.io/redirect/oauth`
   - Select **Finish and create OAuth-In SmartApp**
3. The CLI will display your app credentials — save the **OAuth Client Id** and **Client Secret**.

> ⚠️ Use the **OAuth Client Id**, NOT the App Id.

**Step 2 — Add Application Credentials in Home Assistant**

1. Go to **Settings → Devices & Services**.
2. Click **⋮ → Application Credentials → + Add Application Credentials**.
3. Select **SamsungTV Smart**.
4. Enter your **Client ID** and **Client Secret**.
5. Click **Add**.

> The OAuth2 option will only appear in the integration setup after completing this step.

**Step 3 — Configure the integration**

When adding the integration, select **OAuth2 (Sign in with Samsung)** and follow the login flow.

---

#### Option 2 — SmartThings Integration Link

If you already have the native SmartThings integration configured in Home Assistant:

1. When adding the integration, select **Use SmartThings Integration** (offered
   only when a SmartThings integration is set up).
2. Pick your SmartThings integration in the dropdown, then enter the TV's IP
   address and a name.

> 💡 **From Home Assistant 2026.12 this is the easiest way to SmartThings.** The
> native SmartThings integration now creates your own SmartThings app for you:
> you give it a Personal Access Token with the **application** scopes, once,
> and it does what Step 1 of Option 1 does with the CLI, then signs in with
> OAuth2 and renews the token by itself. Link to it here and this integration
> borrows that token. It still needs an **active SmartThings API plan** on your
> Samsung account (see the box at the top of this section).

---

### Integration Setup

[![Start Setup](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=samsungtv_smart)

Click the badge above to open the config flow directly, or follow these steps manually:

1. Go to **Settings → Devices & Services → + Add Integration**.
2. Search for **SamsungTV Smart** and select it.
3. Choose how to connect. **Local only (no SmartThings)** is the first choice,
   and the default unless OAuth2 is set up: it needs no account, and covers
   power, volume, inputs, apps, picture and sound settings and Art Mode. Pick a
   SmartThings method (see above) only if you have a SmartThings API plan and
   want power metering or the ambient light sensor; you can also add it later
   with **Reconfigure → Authentication**.
4. Enter your **TV's IP address** (a static IP or DHCP reservation is strongly recommended).
5. Follow the on-screen steps. Your TV may prompt you to accept the pairing request — accept it.

> **Note**: Custom integrations installed via the Marketplace (or HACS) do not appear under the "Samsung" brand group in the Add Integration search. If you can't find "SamsungTV Smart" in the search results, use the badge above — it opens the config flow directly regardless.

> **Tip**: If your TV is off and you are using Wake-on-LAN, make sure WOL is enabled in your TV's network settings.

---

### Options

After initial setup, click **Configure** on the integration card to access these options:

| Option | Description |
|---|---|
| **Source list** | Define custom input sources (JSON: `{"HDMI 1": "KEY_HDMI1", ...}`); on supported IP Control TVs, local sources can use values such as `IP_HDMI1`. A list left empty is auto-discovered from SmartThings and then holds `ST_` keys only — see [Which channel a source key uses](#which-channel-a-source-key-uses). Left empty without SmartThings, the HDMI inputs the TV lists are offered under the TV's own names — see [Inputs from the TV's own list](#inputs-from-the-tvs-own-list) |
| **App list** | Define custom app shortcuts (JSON `{"name": "id"}`). Usually unnecessary — most TVs auto-list their home-screen apps as sources; see [Where the app list comes from](#where-the-app-list-comes-from-and-why-older-tvs-may-show-none) |
| **Channel list** | Favourite channels (JSON `{"name": "number@source"}`, e.g. `{"Rai 1": "1@TV"}`, or a stream URL). They appear in the source list, and `media_player.play_media` with `media_content_type: channel` accepts either a **number** or one of these **names** (matched ignoring case and spaces, so "RAI1" finds "Rai 1") — which is what voice assistants such as Alexa send. A channel asked for while an app is running switches to the TV tuner first. A channel that cannot be set (unknown name, no tuner source) now fails the action with an error instead of being dropped silently |
| **Channel name map** | Map TV-reported tuner numbers to display names, e.g. `{"2": "Rai 2"}`. Used for `media_title` and logo lookup only when SmartThings does not provide a useful channel name; does not add selectable favourite channels. |
| **App load method** | How to load the app list: All, Default, or Disabled |
| **App launch method** | Standard, Remote, or REST |
| **Power on method** | How the TV is woken when it is off: **Wake-on-LAN** (default), **SmartThings**, or **IP Control**. This is an explicit choice, not "whatever is available" — pairing IP Control does not make it the wake method. Note that IP Control cannot wake a set that has left the network (port 1516 stops answering when it is off, and the integration then falls back to WOL), so on a Frame that drops off Wi-Fi in standby, **SmartThings** is the reliable option, with WOL next if the magic packet reaches it |
| **WOL repeat count** | Number of WOL packets sent (1–5) |
| **SmartThings interval when on** | How often SmartThings is polled while the TV is on (0 or 5–600 s, default 30; values below 5 count as 5). **0** = only once at each power-on, refresh command skipped; changes made with the remote while the TV is on then show up at the next power-on. Each poll is a cloud call counted by your SmartThings API plan — see [Keeping the call volume down](#smartthings-authentication) |
| **SmartThings interval when off** | Keepalive poll of SmartThings while the TV is off — for Home Assistant that includes a Frame showing art (0 or 30–3600 s, default 300; values below 30 count as 30). **0** = no cloud calls while off; power-on is then detected locally only, so keep it above 0 if the local WebSocket cannot reach the TV. 300 s is 288 calls/day per TV, 30 s is 2,880 |
| **Use ST channel info** | Use the channel name and number from SmartThings. Decides whether the polled data is used, not whether SmartThings is called — see the two intervals above |
| **Use ST status info** | Use the power state from SmartThings alongside local detection. Decides whether the polled data is used, not whether SmartThings is called — see the two intervals above |
| **Show channel number** | Display channel number alongside channel name |
| **Use mute state for power detection** | For TVs that reopen their network connection for a while after standby, so the media player flips back on although the screen is black (often 2018 and older models, which report no power state). When an off TV seems to come back on, the integration reads its mute state over UPnP (local) and keeps it off while the TV does not answer or reports muted; the first unmuted answer counts as on. If you power the TV on while it is muted, it shows on once it is unmuted |
| **Logo option** | Show logos for apps/channels (local or remote) |
| **Sync turn on/off** | Optional entity to mirror TV power state |
| **External power entity** | Use an external sensor to determine power state |
| **Toggle Art Mode on Power** | Frame TVs only. Makes the media player's **toggle** action switch between TV and Art Mode instead of powering off, like a short press of the Frame remote's power button: Art Mode → TV, TV → Art Mode, standby → on. `turn_on`, `turn_off` and the Power switch are not affected |
| **Frame Art on a non-Frame TV** | Enable the Art Mode entities on a TV that reports itself as not a Frame but runs the art app (for example the 2026 Micro RGB R95H). Off by default; see [Frame Art on a non-Frame TV](#frame-art-on-a-non-frame-tv) |
| **Source after leaving Art Mode** | Input or app (a name from the source or app list, or an id such as `HDMI1`) to switch to when Art Mode is turned off **from Home Assistant** — the Art Mode switch or `art_set_artmode`. Empty (default): the TV goes back to its last source, which on a Frame is often *TV*, i.e. Samsung TV Plus starting a channel. Not applied when Art Mode is left with the remote, so it never overrides what someone picks by hand, nor when the TV announces it is going to standby — on a Frame, turning Art Mode off is often turning the TV off, and then there is no source to switch to |
| **IP Control poll interval** | How often the local IP Control state is read (5–600 s, default 10). This snapshot carries the input source, picture/sound modes and — on the tuner — the channel number, so it decides how fast those follow a change made with the remote. A change made from Home Assistant (source, volume, mute, sound mode) is read back 1 s and 3 s after the command instead, whatever this interval, and so is a change the TV reports on its quick-settings channel (an input switched with the remote, for instance). Without IP Control (or when its input does not map to the source list), the active input is read from the TV's local quick-settings channel instead, at this same interval. Local LAN calls, no cloud quota: lower is fine on modern panels, raise it if an older TV is slow to answer |
| **Ping port** | Port used to detect TV presence |
| **WS name** | Name shown on the TV when pairing (default: `[Home Assistant]`) |

### Channel names and logos without SmartThings

Add mappings under **Configure → Show advanced options → Configure Channel Name
Map**:

```json
{
  "7": "La7",
  "2": "Rai 2"
}
```

When live TV is playing, the integration matches the TV-reported
`media_channel` number. A mapped name supplies `media_title` and the existing
Jaruba logo lookup when SmartThings does not provide a useful channel name;
otherwise SmartThings' name remains preferred. Without SmartThings, this
requires **IP Control to be paired and enabled**, since it supplies the local
`media_channel`. Unmapped channels and apps use their normal title/logo
behavior. This map does not add selectable channel favourites; those remain in
the separate **Channel list**.

> **IP Control moved.** Pairing and the *Enable IP Control* / *Switch Art Mode over IP Control* toggles are no longer in this Options screen — they now live under **Reconfigure → IP Control** (see [Reconfigure](#reconfigure) below).

---
#### Local source selection via IP Control

On TVs that support `inputSourceControl`, input sources can be selected
locally without SmartThings by using the `IP_` prefix in the Source list.

For example:

```yaml
HDMI 1: IP_HDMI1
HDMI 2: IP_HDMI2
HDMI 3: IP_HDMI3
HDMI 4: IP_HDMI4
```

The `IP_` prefix is removed before the value is sent to the TV, so
`IP_HDMI4` calls `inputSourceControl` with `HDMI4`.

IP Control must be paired and enabled under **Reconfigure → IP Control**.

Support for `inputSourceControl` is model- and firmware-dependent.
TVs that do not expose this method may return `-32601 "Method not found"`.

#### Inputs from the TV's own list

With the Source list left empty and SmartThings not configured, the source
list used to be `TV`, a generic `HDMI` and the apps. The TV's quick-settings
channel lists its connected inputs with the names the TV shows, and each HDMI
input in that list is now offered as a source under that name, after `TV` and
`HDMI`. On a 2023 S90C that listed HDMI2 as "PC" and HDMI4 as "Apple TV":

```
TV, HDMI, PC, Apple TV (HDMI4), …apps…, Apple TV, …
```

- **The inputs are offered once the TV's apps are known** (from the connection
  or from the saved copy), so a name never changes meaning: until then the list
  is `TV`, `HDMI` and whatever the apps give.
- **An input and an app with the same title stay apart.** The app keeps its
  name (selecting `Apple TV` opened the app before, and still does); the input
  gets its port added, `Apple TV (HDMI4)`, and that is also what the current
  source reads while the input is on screen. The port is only added on a clash.
- **Only connected inputs are listed** by the TV, and the list is read again at
  the IP Control poll interval: an input appears when a device is plugged in
  and goes when it is unplugged, without a reload.
- **Switching is local**: the quick-settings channel first, then
  `inputSourceControl` when IP Control is paired, otherwise the `KEY_HDMI<n>`
  remote key.
- **The names are the TV's.** Rename an input on the TV and the source follows.
  For names that never move, define the Source list yourself: a configured
  list is used exactly as written and nothing is added to it.

A TV with SmartThings configured keeps its SmartThings discovery. On a Frame
the inputs are offered the same way (measured on a 2026 one); a Frame 2024 was
seen to rename an input through CEC while it is in use, and the source follows
that too. The old name is then rejected as an unsupported source. If an
automation or the *Source after leaving Art Mode* option needs something fixed,
use the port id (`HDMI3`), which selects the input whatever its title as long as
the TV lists it, or configure the Source list. A Frame that lists no inputs
(seen on a 2023 one) keeps the default list.

#### Which channel a source key uses

The prefix on a source-list value decides the channel, and there is no
negotiation: `IP_…` goes over local IP Control, `ST_…` over the SmartThings
cloud, and anything else is sent as a WebSocket key.

That matters because **a source list left empty is auto-discovered from
SmartThings**, and the discovered list contains `ST_` keys only:

```
loaded sources list from SmartThings: {'TV': 'ST_TV', 'CINEMA 60': 'ST_HDMI3'}
```

Until 8.14.3 an unreachable cloud therefore took every source switch with it,
including the **Source after leaving Art Mode** option, which resolves through
the same path. Since 8.14.3, a `ST_` key whose cloud is not configured or not
available falls back to the equivalent **WebSocket key** — `ST_HDMI3` →
`KEY_HDMI3`, `ST_TV` → `KEY_TV`, and the channel/volume step keys. It is the
right order of preference now that SmartThings API access is a paid plan: the
key is local and costs nothing.

Three caveats worth knowing:

- **Only exact equivalents fall back.** `ST_MUTE` / `ST_UNMUTE` ask for a
  *state* while `KEY_MUTE` toggles, and `ST_VOL<n>`, `ST_CH<n>` and `ST_VD:…`
  set values no single key expresses. Those still need SmartThings, and say so
  in the log rather than sending something that only half works.
- **The numbered HDMI keys are not guaranteed.** `docs/Key_codes.md` lists the
  generic `KEY_HDMI` but not `KEY_HDMI1`…`KEY_HDMI4`, so whether a model
  honours them is a per-set question. Because a WebSocket key is
  fire-and-forget, the integration reads the input back through
  `getTVStates.inputSource` when IP Control is paired and warns if the TV did
  not move — so a set that ignores the key is visible in the log instead of
  failing quietly.
- **On a Frame, the WebSocket key is the only local option.**
  `inputSourceControl` is not implemented on Frame 2024, so `IP_HDMI3` answers
  `-32601` there. Input selection on a Frame is a WebSocket key or SmartThings,
  nothing else.

**If you want source switching that never needs the cloud**, define the list
yourself rather than leaving it to discovery: `IP_HDMI1` on a TV that supports
`inputSourceControl`, `KEY_HDMI1` otherwise.

---
### How control works — and what *App launch method* actually does

These are two different layers. Don't confuse the **App launch method** option with how
the integration *connects* to the TV.

#### App launch method (an option — app launching only)

The **App launch method** option (*Standard / Remote / REST*) only decides which channel is
used to **launch an application**. It has no effect on power, keys, volume, sources or Art Mode.

| Value | What it does |
|---|---|
| **Standard** | `ms.application.start` over the control WebSocket channel (falls back to remote). Recommended. |
| **Remote** | `ed.apps.launch` over the remote WebSocket channel (same channel as key presses). |
| **REST** | `POST /api/v2/applications/{id}` over HTTP. Samsung deprecated it and it is often a no-op on 2022+ sets — but not everywhere: on a 2026 Frame Pro (QE75LS03HWUXXH) it is the **only** method that launches anything, and a wrong id answers 404 there, so it is genuinely being processed (#351). |

> **Recommendation:** leave this on **Standard**, and switch if launches do nothing —
> **Remote** first, then **REST**. Both WebSocket methods are fire-and-forget, so a TV
> that ignores them reports no error; since 8.15.1 the integration reads the app's REST
> status after a WebSocket launch and logs a warning, once per reload, naming the option to
> change when the app never came up.

#### Launching one app with a different method

The option is per TV, but a single app can be sent another way without changing it:
append `@run_app`, `@run_app_remote` or `@run_app_rest` to the app name in a
`media_player.play_media` call.

```yaml
action: media_player.play_media
target:
  entity_id: media_player.lounge_tv
data:
  media_content_type: app
  media_content_id: YouTube@run_app_rest
```

Use it in the `play_media` call, **not** in the `app_list` option: the value stored there
is also what the integration asks the TV about to know which app is running, and a
suffix on it would stop that app ever being detected as the current source.

#### Launching an app into specific content (deep link)

Some apps open straight into a piece of content (a TV channel, a film) when
they are launched with data. Pass that data as `extra.launch_data`: the
integration sends it unchanged as the `data` of the TV's own
`ms.application.start` command.

```yaml
action: media_player.play_media
target:
  entity_id: media_player.lounge_tv
data:
  media_content_type: app
  media_content_id: JiVjiXaGco.OrangeTV
  extra:
    launch_data:
      id: "11077"
```

- Which keys an app reads, and the values it expects, are the app's own: the
  integration knows none of them. The example opens a channel in the Spanish
  Orange TV app (#518); other apps take other data, or none.
- The TV must be on, and the launch uses the WebSocket control channel: an app
  name ending in `@run_app_rest` or `@run_app_remote` is refused with
  `launch_data`, since those launches cannot carry it.
- Whether an app that is **already open** acts on a new deep link is also up to
  the app. Some only read their launch data at startup; close the app first
  (a long press of `KEY_RETURN` closes it on many sets) if it ignores it.

#### Where the app list comes from (and why older TVs may show none)

The apps in `source_list` (and the `select.<tv>_source` dropdown) are filled from the
first of these that returns anything:

1. **The quick-settings channel (MobileBFF), on newer TVs (≈2024+).** It lists the
   home-screen tiles with the Tizen id the TV itself uses, so the apps appear as sources
   and launch by that id — no manual setup, always current, nothing to maintain. Since
   9.0.5 the last list is cached on disk, so the apps are present immediately after a
   Home Assistant restart even while the TV is in Art Mode or off (the channel itself is
   open only in normal viewing). This is why these TVs auto-populate their apps.
2. **The legacy WebSocket installed-app list** (`ed.installedApp.get`), the classic path
   on older sets. Some models answer it, some don't.
3. **A manual list** under **Advanced Options → Configure Applications** (`name: id`).

**Older sets (e.g. a 2020) may expose neither auto list** — they have no MobileBFF app,
and their firmware often doesn't answer the legacy query. Then the dropdown shows only
inputs, and the **manual Application list is the intended fallback** (it is not a sign of
a broken remote: if app launching works, the WebSocket is authorised — the TV just does
not serve an app list). When you do enter apps by hand:

- prefer the **Tizen application id** (e.g. `LBUAQX1exg.Hulu`) over a numeric Samsung
  content id, which drifts between firmwares and silently stops launching when it no
  longer matches (both WebSocket launch methods are fire-and-forget);
- on a set that accepts the WebSocket launch and ignores it, set **App launch method →
  REST** for the whole TV, or launch that one app with the `@run_app_rest` suffix in
  `play_media`. Do not put the suffix in the list itself (see
  [above](#launching-one-app-with-a-different-method));
- find an app's current id from its REST status, or the TV's `ms.application.get`.

[docs/App_list.md](docs/App_list.md) has the format, known ids and how to check one.

A TV that serves an auto list needs **no** manual entries — selecting the app from the
dropdown launches it by the TV's own id. Keep a manual entry only for an app that is not
on the TV's Home/First Screen (so it is not a MobileBFF tile) on a set that also does not
answer the legacy query.

#### Connection layers (the architecture — they coexist)

The integration does **not** pick a single connection mechanism. Three layers run together,
each with its own job:

| Layer | Transport | Role |
|---|---|---|
| **WebSocket** | Local, ports 8001/8002 | Primary control: power, keys, volume, sources, app launching, and Frame Art Mode. |
| **SmartThings** | Cloud (OAuth2 / SmartThings integration link) | Status polling (power, input, channel, picture/sound mode) and optional power-on. Read-mostly — not a local command channel. |
| **IP Control** | Local JSON-RPC, port 1516 | Optional. Reliable power on/off without SmartThings, local source selection on supported TVs, plus optional Art Mode control. Paired and toggled under [Reconfigure](#reconfigure). |

> The three layers are complementary, not alternatives. *App launch method* sits **on top of**
> the WebSocket layer (two of its three values are WebSocket channels); it is not a fourth
> connection mechanism.
>
> ---
> 
### Reconfigure

To change connection or credentials after setup, open **Settings → Devices & Services → Samsung TV Smart → Reconfigure**. The flow is split into clear sections so you only touch what you need:

| Section | What it changes |
|---|---|
| **Connection** | TV IP address and WebSocket port (8001, or 8002 for SSL-only TVs). Use **8001** unless your TV only answers on **8002**. The integration also falls back between the two ports automatically at runtime if a firmware update filters the configured one. |
| **Authentication** | The auth method (OAuth2 / SmartThings link / No SmartThings). For OAuth2, selecting it starts the login flow immediately. An entry still on a Personal Access Token defaults to No SmartThings. |
| **SmartThings device** | Which SmartThings device this TV points at. Re-select it after the TV gets a **new device id** — see below. |
| **IP Control** | Pair the local JSON-RPC channel (port 1516 on 2020+ models, 1515 on 2019 and earlier — both are tried) and, once paired, toggle **Enable IP Control** (reliable power on/off without SmartThings) and **Switch Art Mode over IP Control** (art-mode *writes* over JSON-RPC, ⚠️ off by default — see the warning below; Art Mode *detection* reads the TV over IP Control either way). To pair, check *Pair now* with the TV **ON and in normal viewing (not Art Mode)** and accept the on-screen prompt. |

> **When to use *SmartThings device*.** A TV re-registers in SmartThings under a
> **new device id** after a mainboard repair, a factory reset, or being removed
> and re-added in the SmartThings app. The stored id is then refused for good,
> with `Forbidden` in the log and every cloud-only value (channel name, picture
> mode, sound mode, power metering) frozen — while local control keeps working.
>
> Re-selecting the TV here writes the new id and reloads the integration, **keeping
> your entities, their history and your automations**. Deleting and re-adding the
> integration would not.
>
> If the TV has just been repaired or reset, link it in the SmartThings app
> **first** — there is nothing to select until it appears there.

> ⚠️ **Do not enable *Switch Art Mode over IP Control*** unless you know your firmware handles it — the art-mode writes it allows can break Art Mode entirely and may need a factory reset to recover (seen on QE55LS03D fw 2123). Detection does not need it: the TV's art-mode getter is read whenever IP Control is enabled. See [IP Control reports Art Mode "on" when it isn't](#ip-control-reports-art-mode-on-when-it-isnt).

---

## Entities

**Not every TV gets every entity** — most are created only when the channel
they depend on is available. A plain (non-Frame) TV without SmartThings or IP
Control gets just the media player and remote; that is expected, not a fault.
The **Requires** column below says what each one needs.

| Entity | Type | Requires | Description |
|---|---|---|---|
| `media_player.<tv_name>` | Media Player | — | Main TV control entity |
| `remote.<tv_name>` | Remote | — | Send remote key sequences. Its on/off state follows the media player |
| `switch.<tv_name>_power` | Switch | — | Power the TV on/off: IP Control when paired, then SmartThings, then WebSocket/WOL. On a 2024+ Frame with neither IP Control nor SmartThings, *off* can only toggle Art Mode — see [Power off only switches Art Mode](#power-off-only-switches-art-mode-frame-2024) |
| `select.<tv_name>_picture_mode` | Select | SmartThings **or** IP Control | Change picture mode (Standard, Movie, etc.). The list and the current mode come first from the TV itself, over its local quick-settings channel: the modes the current input offers, updated within a second of an input switch or a change made with the remote, with no cloud request (a Frame 2024 lists FILMMAKER MODE on the TV input and not on HDMI). When that channel does not answer: with SmartThings the options are the TV's per-input list from the cloud, as named in its menu; without it, IP Control offers Dynamic, Standard, Movie, FILMMAKER MODE and Eco (plus any other mode the TV reports), translated by Home Assistant and stable across TV menu languages — measured on a Frame 2024 and a 2026 S95H. With AI Mode on, a TV offers AI Optimised and AI Customisation instead — see [Picture mode with AI Mode on](#picture-mode-with-ai-mode-on). Available in normal viewing, not in Art Mode |
| `select.<tv_name>_source` | Select | Media player | The media player's source list (inputs, apps, channels) and current source as a select; selecting calls `media_player.select_source`. Added because the Home Assistant mobile app's media player dialog showed only the current source of the list. Mirrors the published state, no request of its own; unavailable while the TV is off, keeping its options |
| `select.<tv_name>_sound_mode`, `_ai_mode`, `_sleep_timer`, `_energy_saving_solution`, `_game_mode`, `_picture_clarity`, `_contrast_enhancer`, `_color_tone`, `_color_space`, `_digital_audio_format`, `_picture_size` | Select | Local (quick-settings channel) | The TV's own quick settings, read and set locally with no SmartThings call. Options and labels are the TV's, in its menu language, and follow the input (with a receiver on, sound mode offers Standard only). A change made with the remote shows within a second; a selection counts as done only once the TV reports it. Each entity appears the first time the TV reports that setting, so a TV without it gets none. Unavailable while the TV is off or in Art Mode, or when the TV greys the setting out. `color_tone` is not added when IP Control is paired (its own select covers it). `picture_size` is offered only while the TV lists several sizes; on some inputs that tile only opens a menu. Measured on a Frame 2024 |
| `select.<tv_name>_speaker_select` | Select | SmartThings **or** IP Control | Audio output — TV speaker, external, or Q-Symphony when a compatible soundbar is paired. With IP Control, when the TV lists several external devices it only reports "External", so the device in use is the name the TV gives on its quick-settings channel (the local connection, no SmartThings needed), read again on the select's refresh interval |
| `select.<tv_name>_color_tone` | Select | **IP Control** | Colour tone / white balance preset |
| `number.<tv_name>_backlight` | Number | **IP Control** | Panel backlight level. The TV keeps one per picture mode (and per SDR/HDR), so it is read again about 6 s after a picture mode change: after a mode set from Home Assistant, or, for a change made with the remote, once the picture mode sensor has noticed it (10 s by default) |
| `number.<tv_name>_contrast` / `_brightness` / `_sharpness` / … | Number | **IP Control** | Expert picture calibration sliders (normal viewing only) |
| `button.<tv_name>_reboot_tv` | Button | **IP Control** | Reboot the TV |
| `select.<tv_name>_sound_mode_ip_control` | Select | **IP Control** | Sound mode, for setups without SmartThings where the quick-settings sound mode is not offered (it is on 2024+ sets, hence the "(IP Control)" suffix). Offers Standard and Amplify; any other mode the TV reports (Movie, Music, Adaptive Sound on models that have them) is learned and offered from then on, restarts included. With a soundbar on HDMI ARC the TV uses separate soundbar modes (Standard, 3D Surround, DTS Virtual:X, Bass Boost, Game, Adaptive): all six are offered as soon as the TV reports one of them, and the TV then refuses Standard. Its current value is also in the sound mode sensor. **Disabled by default.** Normal viewing only |
| `switch.<tv_name>_auto_hdr_remastering` / `_brightness_optimization` / `_motion_lighting` / `_auto_power_saving` / `_led_clear_motion` / `_energy_saving_solution_ip_control`, `select.<tv_name>_auto_motion_plus` / `_noise_reduction` / `_apply_picture_settings` / `_peak_brightness` / `_local_dimming` / `_contrast_enhancer` / `_hdr_tone_mapping` / `_color_space_ip_control`, `number.<tv_name>_gamma_bt_1886` / `_blur_reduction` / `_judder_reduction` | Switch / Select / Number | **IP Control** | Expert picture and eco settings, each accepted live on a 2024 Frame (QE55LS03DAUXXN), a 2025 Frame (QN55LS03FAFXZA), a 2026 S95H (TQ65S95HFTXXC) or a 2026 S99H (QE65S99HATXXU). HDR tone mapping (Active / Static) can only be changed while HDR content is playing; in SDR the TV refuses it. Auto Motion Plus (Auto / Custom) is refused while Quick Media Switching is on for the input (measured on a 2024 Frame), and with the input type set to PC or with Game Mode on (measured on a 2026 Frame): change that on the TV first. Noise reduction, blur reduction, judder reduction (0–10) and LED Clear Motion can only be changed while Auto Motion Plus is on **Custom**; turning LED Clear Motion on makes the TV set blur to 0 and judder to 10. When the TV refuses a change, the error says which of these conditions to check. A model can also lack a setting or a value: a 2023 32" Frame has no blur reduction and refuses noise reduction on High. Local dimming (Low / Standard / High) is **untested**: its values come from the TV's own menu, and no TV with dimming zones has been measured yet. It stays unavailable on a TV without them, such as a standard Frame or an OLED; feedback from a Neo QLED or Frame Pro is welcome. Color space offers Auto, Native and Custom, in SDR and HDR. Energy saving solution is the quick-settings tile that caps the backlight and makes backlight writes fail with `-32002` while it is on — switch it off from here if your backlight automation stops applying. Three of them are also reachable as quick settings on 2024+ sets, so the IP Control ones are shown as "Contrast enhancer (IP Control)", "Color space (IP Control)" and "Energy saving solution (IP Control)" to keep them apart. **Disabled by default** — enable the ones you want. Normal viewing only (unavailable in Art Mode or while off). Picture size (see the quick settings above), gamma mode, white balance and the IP Control app list are left out on purpose: the TV refused their writes, offered one usable value, has no known safe ranges, or lists apps without ids it can launch |
| `switch.<tv_name>_art_mode` | Switch | Frame TV | Toggle Art Mode on/off |
| `sensor.<tv_name>_frame_art` | Sensor | Frame TV | Currently displayed artwork info |
| `sensor.<tv_name>_personal` / `_store` / `_other` | Sensor | Frame TV | Thumbnail folder size (MB) per subdirectory, with a `file_list` attribute for gallery cards (auto-created in v7) |
| `select.<tv_name>_matte_type` / `_matte_color` | Select | Frame TV | Art Mode matte style and colour |
| `select.<tv_name>_motion_sensitivity` / `_motion_timer` / `_brightness_sensor` | Select | Frame TV | Frame motion detector and ambient light sensor settings. The last values are kept across a restart and read again in Art Mode |
| `number.<tv_name>_art_mode_brightness` / `_art_mode_color_temperature` | Number | Frame TV | Art Mode panel brightness and colour temperature |
| `button.<tv_name>_art_mode_brightness_reset` | Button | Frame TV | Reset the Art Mode brightness to the TV default (same as the Art Mode menu entry) |
| `sensor.<tv_name>_art_orientation` | Sensor | Frame TV | Panel orientation reported by the art app: `landscape` / `portrait` (diagnostic). Read in Art Mode; at other times it changes only if the TV announces a rotation |
| `sensor.<tv_name>_art_metadata` | Sensor | Frame TV + [Artwork Identification](#artwork-identification) | Title, artist and description of the current artwork |
| `sensor.<tv_name>_power` / `_energy` / `_energy_difference` / `_power_energy` / `_energy_saved` | Sensor | SmartThings (TV reports `powerConsumptionReport`) | Power (W) and energy (kWh), usable in the Energy dashboard. When the TV reports 0 W, *Power* shows the average draw over the last report window (attribute `source` says so); *Energy difference* is the energy of one report window (`total`, `last_reset` = window start, attributes `report_start` / `report_end`). Not polled while the TV is off |
| `sensor.<light_sensor>_illuminance` / `_brightness_intensity` | Sensor | SmartThings (Frame with a light sensor) | Ambient light in lux and the TV's brightness level, on the light sensor's own SmartThings child device; stay live while the TV is off |
| `sensor.<tv_name>_ambient_light_level` | Sensor | Local (TV reports it) | Ambient-light level read locally over the quick-settings channel — no SmartThings. A device-specific index (roughly 0–10: 0 in the dark, higher in a lit room), **not lux**, so it has no unit. Updates on its own without polling. Live whenever the TV is on, Art Mode included; unavailable while it is off and on a TV that does not report it. Diagnostic. Named `_ambient_light` if it was created by 9.18.0 |
| `sensor.<tv_name>_input_source` / `_picture_mode` / `_sound_mode` / `_picture_size` / `_mute` / `_volume` | Sensor | **IP Control** | Read-only TV state from one shared IP Control poll; unavailable while the TV is off |

Where:

- **SmartThings** — an API key and device ID are configured (see [SmartThings Authentication](#smartthings-authentication)).
- **IP Control** — the local JSON-RPC channel (port 1516) is **paired** *and*
  *Enable IP Control* is on, under **Reconfigure → IP Control**. Pairing is
  optional and is **not** done automatically: if you have never paired it, none
  of the entities marked *IP Control* exist. See [Reconfigure](#reconfigure).

  > **Not every Samsung TV has it.** IP Control is a server the TV runs, opened
  > by the *IP Remote* setting in its menus — but many models, older ones
  > especially, do not run it at all, so having *IP Remote* on proves nothing.
  > Pairing tries both known ports: **1516** (2020 and later) and **1515**
  > (2019 and earlier — Samsung moved the port once). If it fails **instantly**
  > with "could not reach the TV", nothing is listening on either. Check
  > *IP Remote* first: on a 2026 Frame (GQ55LS03HAUXZG) port 1516 stayed closed
  > until it was on, and the option is only available once *Power On with Mobile* is
  > on in the same Expert Settings menu. With *IP Remote* on and the port still
  > closed, no change of TV settings will help. To confirm from a shell:
  >
  > ```bash
  > nc -vz <tv-ip> 1516 ; nc -vz <tv-ip> 1515
  > ```
  >
  > Everything else in the integration works without it.
- **Frame TV** — the TV reports Art Mode support. Detected automatically.

> **Note:** The `folder-gallery-card` Lovelace card is bundled with this integration and registered automatically. No manual installation or resource configuration required.

> **One-click Frame upload:** The `samsung-art-upload-card` Lovelace card is also bundled and auto-registered. Add it to any dashboard to pick an image on your phone or laptop and push it straight to The Frame — no pre-placed file, no folder sensor, no coding:
>
> ```yaml
> type: custom:samsung-art-upload-card
> entity: media_player.samsung_frame   # optional; a picker is shown if omitted
> matte: shadowbox_polar               # optional default matte
> title: Upload to The Frame           # optional
> ```
>
> The card POSTs the selected image to the integration's authenticated endpoint (`/api/samsungtv_smart/art_upload`), which reuses the `art_upload` service to display and refresh it on the TV.

### Media Player Attributes

In addition to standard media player attributes, the following are available:

- `picture_mode`, `picture_mode_list`
- `sound_mode`, `sound_mode_list`
- `channel`, `channel_name`, `channel_number`
- `app_name`, `app_id`, `source`, `source_list`
- `input_source` — the physical input (`HDMI1`, `TV`…) when local status is
  available, next to the visible app in `app_name` / `app_id`
- `ip_address`, `config_entry_id`
- `screen_resolution` — the panel's native resolution (e.g. `3840x2160`), used
  to fit uploaded images to the screen
- `art_mode_status` — `on` or `off` on Frame TVs; **absent** when the TV is in
  standby. See [Detecting Art Mode vs. watching TV](#detecting-art-mode-vs-watching-tv)
- `frame_art_last_result` — outcome of the last Frame Art service call (live only: not written to the recorder, an artwork list is far larger than its 16 KiB attribute limit)

### Reusing local Art Mode status

When a fresh shared IP Control response is available, the media player reuses
its picture mode instead of requesting power and Art Mode separately. It keeps
the existing direct reads and timing when that response cannot be used.
Mode-change events still request an immediate update.

### Additional app detection

Use **Additional apps to detect** in Advanced Options for apps missing from the
TV's app list. Enter each app's name and native Tizen app ID, for example:

```yaml
Video player: com.example.player
Browser: com.example.browser
```

An empty list adds no extra requests. Configured apps count as current only when
the TV reports them as visible. A recent reading from the normal tracker avoids
an extra REST check; missing or stale readings keep the fallback. Checks share
a two-second limit, move past apps that do not answer, and clear the old app name
when no visible app is found.

Additional app checks have their own **Additional app refresh interval**,
defaulting to 30 seconds. Each app still needing REST status has at most 120
scheduled requests per hour at that interval (720 per hour at five seconds),
and the result is cached between refreshes. A source command or Art Mode
transition allows an earlier refresh.

The existing `source` behaviour is unchanged. `input_source` separately reports
the physical input ID, such as `HDMI1` or `TV`, when local status is available;
`app_name` and `app_id` identify the visible native app.

### Detecting Art Mode vs. watching TV

A Frame has three modes — standby, Art Mode, and normal viewing. By default,
the media player reports them as follows:

| the panel is | `media_player` state | `art_mode_status` |
|---|---|---|
| in standby | `off` | *(absent)* |
| showing artwork | `on` | `on` |
| being watched | `on` | `off` |

By default, Art Mode reports `on` because the panel *is* powered: it answers commands,
accepts uploads, and `turn_on` would do nothing. The distinction lives in the
attribute. The optional **Report media player off in Art Mode** setting below
can instead report artwork as `off`. Without that option, automate on
"someone is actually watching" as follows:

```yaml
template:
  - binary_sensor:
      - name: TV actually being watched
        state: >
          {{ is_state('media_player.YOUR_TV', 'on')
             and state_attr('media_player.YOUR_TV', 'art_mode_status') != 'on' }}
        delay_on: "00:00:05"
```

The `delay_on` matters: waking from standby powers the panel *before*
`art_mode_status` settles (up to ~30–45 s when the value comes from the
SmartThings cloud rather than local IP Control), so without it a TV waking
straight into Art Mode briefly looks like someone switched it on. Debouncing
the rise only keeps "turned off" instantaneous.

### Optional off state during Art Mode

Enable **Report media player off in Art Mode** to show the media player as `off`
while artwork is displayed. `art_mode_status` remains `on`, and the Power switch
still shows that the TV is physically on. Turning the media player on returns
to normal viewing.

The option is disabled by default. Status updates and controls continue while
artwork is showing.

### Frame Art on a non-Frame TV

The art entities and services are created when the TV's device information
says `FrameTVSupport: "true"`. Some sets say `"false"` and run the art app
anyway: a 2026 Micro RGB (MRN75R95HAFXZA) answers `api_version 6.0.0.0` on the
art-app channel and takes Art Mode on/off, Art Store slideshows and mattes like
a Frame.

For such a TV enable **Frame Art on a non-Frame TV** in the advanced options.
The integration then asks the art-app channel for its version and enables the
art features only when it answers; on a TV without the app no art entities are
created. Have the TV on the first time, so the channel can answer.

Expect only what the set has. The R95H has no motion or brightness sensor and
its art app says so (`support_motion_sensor` / `support_brightness_sensor`
FALSE), so the Motion Sensitivity, Motion Timer and Brightness Sensor selects
are not created for it, as on a Frame without the sensor. Art Mode on/off, the
Frame Art sensor, Art Store slideshows and mattes are what has been tested on
it; the other art entities and the cards are offered as on a Frame.

Turning the option off again stops creating the art entities at the reload it
triggers; their entity-registry entries stay behind as unavailable until you
delete them. A Frame's own confirmation is never touched. Off by default.

### Frame Art Sensor Attributes

- `art_mode` — current Art Mode state
- `content_id` — artwork content ID
- `content_type` — artwork category
- `thumbnail_url` — URL of the thumbnail (if downloaded), served privately by the integration
- `art_rotation` — `landscape` / `portrait`
- `art_picture_mode` — Art Mode picture type (raw value from the TV, see `art_set_picture_mode`)
- `art_device_info` — the art app's capability flags (`support_motion_sensor`, `support_brightness_sensor`, `support_color_tone`, `resolution_type`, `tv_flash_size`…)

Entity names and their options are translated in 36 languages. They follow the TV's own labels where it has them; the others are translated here and mostly not reviewed by native speakers, so corrections are welcome. The setup screens and the actions are fully translated in Bulgarian, English, French, Italian and Spanish; German, Dutch, Hungarian and Brazilian Portuguese have the setup screens and part of the actions.

---

## Services

### Standard TV Services

These are called on the `media_player` entity.

| Service | Description |
|---|---|
| `media_player.turn_on` | Turn on the TV (WOL or SmartThings) |
| `media_player.turn_off` | Turn off the TV |
| `media_player.volume_up/down` | Adjust volume |
| `media_player.mute_volume` | Mute/unmute |
| `media_player.set_volume_level` | Set volume level (0.0–1.0) |
| `media_player.select_source` | Switch input source or launch an app |
| `media_player.play_media` | Send a key command, open a web page (`browser`) or play a media URL (`url`) |
| `samsungtv_smart.select_picture_mode` | Change picture mode |
| `samsungtv_smart.start_hue_sync` | Start Philips Hue Sync (launches the Hue Sync TV app first if no sync session is running) |
| `samsungtv_smart.stop_hue_sync` | Stop Philips Hue Sync |
| `samsungtv_smart.send_text` | Type a text string into a native Tizen text field |
| `remote.send_command` | Send raw key commands (via remote entity) |

**Sending key commands via `play_media`:**

```yaml
action: media_player.play_media
target:
  entity_id: media_player.samsung_tv
data:
  media_content_type: send_key
  media_content_id: KEY_MUTE
```

**Opening a web page:** use `media_content_type: browser`.

```yaml
action: media_player.play_media
target:
  entity_id: media_player.samsung_tv
data:
  media_content_type: browser
  media_content_id: "https://www.example.com"
```

`browser` goes straight to the TV's browser: IP Control first (`directAccessControl`, the route that loads the URL on 2023–2024 Frames, Tizen 9), then the WebSocket launch, which older sets still take. When neither passes the URL (IP Control not paired, or refused), the browser is opened on its home page and a notification says why and what to do. `url` is meant for a **media file**: it is offered to the TV's DLNA player first, and reaches the browser only if the TV refuses it. Measured on a 2023 Frame, the TV refused a web page and the browser opened it, but a TV whose DLNA player accepts any address would try to play the page as a video, so prefer `browser` for web pages. On some 2025 Tizen 10 sets the TV refuses the browser launch over IP Control and the WebSocket launch does not pass the URL; there is no other local way to open a URL there yet ([#525](https://github.com/TheFab21/ha-samsungtv-smart/issues/525)).

**Playing a YouTube video:** use `media_content_type: url` **with `enqueue`**. The
integration then opens the YouTube app and starts the video in it.

```yaml
action: media_player.play_media
target:
  entity_id: media_player.samsung_tv
data:
  media_content_type: url
  media_content_id: https://www.youtube.com/watch?v=VIDEO_ID
  enqueue: play   # or next, add, replace
```

Without `enqueue`, the address is treated like any other `url` (see above) and the
YouTube app is not used. Give the full `youtube.com` address, not a short
`youtu.be` one. YouTube has to be among the TV's sources.

### Driving the TV like a remote (D-pad, Home, Back…)

Everything the on-screen Samsung remote does is available as a service call, so
you can build a remote dashboard, bind keys to physical buttons, or script a
navigation sequence. Use the `remote.<tv_name>` entity — it takes a **list** of
keys and a repeat count:

```yaml
action: remote.send_command
target:
  entity_id: remote.samsung_tv
data:
  command:
    - KEY_HOME
    - KEY_RIGHT
    - KEY_ENTER
  num_repeats: 1
```

The keys for the navigation cluster:

| Button | Key |
|---|---|
| Up / Down / Left / Right | `KEY_UP` / `KEY_DOWN` / `KEY_LEFT` / `KEY_RIGHT` |
| Select / OK | `KEY_ENTER` |
| Back / Return | `KEY_RETURN` |
| Home | `KEY_HOME` |
| Info | `KEY_INFO` |
| Menu | `KEY_MENU` |
| Guide | `KEY_GUIDE` |
| Exit | `KEY_EXIT` |
| Channel list | `KEY_CH_LIST` |

The full key list is in
[docs/Key_codes.md](docs/Key_codes.md), and known key sequences are in
[docs/Key_chaining.md](docs/Key_chaining.md).
Not every key exists on every model — a key the TV does not know is simply
ignored.

**Timing.** Keys in a sequence are sent 0.5 s apart. When a menu needs longer
to appear, insert a delay in milliseconds as its own step (clamped to
0.2–2 s) — this works in the `media_player.play_media` form, where the sequence
is one `+`-joined string:

```yaml
action: media_player.play_media
target:
  entity_id: media_player.samsung_tv
data:
  media_content_type: send_key
  media_content_id: KEY_HOME+1500+KEY_RIGHT+KEY_ENTER
```

The same string also accepts `ST_` source keys (routed through SmartThings) and
`IP_` source keys (routed through IP Control), so a single sequence can mix
input switching with remote keys.

**Typing text into a native Tizen text field:**

```yaml
action: samsungtv_smart.send_text
target:
  entity_id: media_player.samsung_tv
data:
  text: "hello"
```

**Starting Philips Hue Sync in the background:**

```yaml
action: samsungtv_smart.start_hue_sync
target:
  entity_id: media_player.samsung_tv
```

Use `samsungtv_smart.stop_hue_sync` with the same target to stop syncing.
These services require SmartThings and a Samsung TV with the Philips Hue Sync
TV app and `samsungvd.lightControl` capability. That capability only steers a
sync session that is already running, so `start_hue_sync` launches the Hue Sync
TV app first when none is (since 8.8.12), and `stop_hue_sync` reports that there
is nothing to stop instead of doing nothing. Neither changes the active input.

When SmartThings refuses the command, the error now says why (HTTP status and
SmartThings' own reason), instead of *Unknown error*. A **409 Conflict** means
SmartThings refused the command in the TV's current state, often because the TV
is off or unreachable; the error and the log also give the TV's health in
SmartThings (`ONLINE`, `OFFLINE`, `UNHEALTHY`, or `UNKNOWN` when it could not be
read).

> **Not every TV exposes this capability.** Verified working on an S95C;
> reported absent on a 2022 Frame (`QE65LS03BAUXXH`). Two things can cause that,
> and the error does not tell them apart: the model may not support it at all,
> or the capability may only appear **once the Philips Hue Sync TV app is
> installed on the TV and paired with a Hue bridge**. Set that up first, then
> re-check. To check, with your SmartThings token and device id (both visible in
> *Download diagnostics*):
>
> ```bash
> curl -s -H "Authorization: Bearer YOUR_TOKEN" \
>   https://api.smartthings.com/v1/devices/YOUR_DEVICE_ID \
>   | grep -o 'samsungvd.lightControl' || echo "capability NOT present"
> ```

> **Scope — read this before expecting it to work in streaming apps.** This uses
> Samsung's `SendInputString` (the native **Tizen IME**). It only produces text
> while a **native Tizen text field** is open and focused — for example the
> **Settings search**, the **built-in web browser's** address bar, a **Wi‑Fi
> password**, or a login form. In those fields the on-screen Tizen keyboard is
> visible.
>
> It does **not** work inside the search screens of Netflix, YouTube, Apple TV,
> Prime Video, etc. Those apps draw their **own on-screen character grid** (not a
> Tizen text field), so there is nothing for `SendInputString` to fill. A
> physical Bluetooth keyboard works there because the TV OS injects it as HID
> input at a lower level — but **Samsung's WebSocket remote API exposes no
> alphabet/HID keys** (only directional keys, ENTER, digits, colored and media
> keys), so this cannot be emulated over the network. This is a Samsung API
> limitation, and it's why remote-keyboard cards (e.g. the
> [Universal Remote Card](https://github.com/Nerwyn/universal-remote-card))
> can't type into those app grids on Samsung either.
>
> Equivalent to `media_player.play_media` with `media_content_type: send_text`.

---

### Frame Art Services

These services require a Samsung **Frame TV** with Art Mode. They are called on the `media_player` entity.

| Service | Description |
|---|---|
| `samsungtv_smart.art_get_artmode` | Get current Art Mode status. `status: null` with an `error` when the TV did not answer |
| `samsungtv_smart.art_set_artmode` | Enable or disable Art Mode. `success: true` only once the TV confirms the change; otherwise `success: false` with an `error` saying whether the request reached the TV |
| `samsungtv_smart.art_available` | List all available artworks (optionally filtered by category) |
| `samsungtv_smart.art_get_current` | Get info about the currently displayed artwork |
| `samsungtv_smart.art_select_image` | Display a specific artwork by content ID. Powers the TV on into Art Mode first, unless `wake: false` (then only acts while Art Mode is already on). Returns an `error` when the TV refused or did not answer |
| `samsungtv_smart.art_upload` | Upload a local image to the TV — see [What happens to your image](#what-happens-to-your-image) |
| `samsungtv_smart.art_upload_batch` | Upload every image in a folder — idempotent re-runs (skips unchanged files) + throttle for large batches + optional perceptual duplicate check |
| `samsungtv_smart.art_folder_sync` | Run a [folder sync](#folder-sync) pass now and return what was uploaded, deleted or failed (folder sync must be enabled in the options) |
| `samsungtv_smart.art_identify` | Identify the current artwork (reverse image search + LLM) and return its metadata. Requires the Art Identification option to be configured |
| `samsungtv_smart.art_delete` | Delete a user-uploaded artwork (MY-* IDs only) |
| `samsungtv_smart.art_get_thumbnail` | Download a single artwork thumbnail |
| `samsungtv_smart.art_get_thumbnails_batch` | Batch-download thumbnails for multiple artworks |
| `samsungtv_smart.art_set_brightness` | Set Art Mode brightness (0–100, mapped to the TV scale 0–10). Powers the TV on into Art Mode first, unless `wake: false` |
| `samsungtv_smart.art_get_brightness` | Get current Art Mode brightness |
| `samsungtv_smart.art_change_matte` | Change the matte/frame style of an artwork. Powers the TV on into Art Mode first, unless `wake: false` |
| `samsungtv_smart.art_set_photo_filter` | Apply a photo filter to an artwork |
| `samsungtv_smart.art_get_photo_filter_list` | List available photo filters |
| `samsungtv_smart.art_get_matte_list` | List available matte styles |
| `samsungtv_smart.art_set_favourite` | Add/remove artwork from favourites |
| `samsungtv_smart.art_get_device_info` | Return the art app's capability flags, the panel orientation and the Art Mode picture type |
| `samsungtv_smart.art_set_picture_mode` | Set the Art Mode picture type (raw TV value; read the current one first with `art_get_device_info`) |
| `samsungtv_smart.art_set_slideshow` | Configure slideshow (duration or `off`, shuffle, category — a My Collection category or an Art Store collection's full id). Reports an error when the TV doesn't acknowledge, and returns the status read back afterwards. Alias of `art_set_auto_rotation` — auto-routed to whichever API the TV speaks. Powers the TV on into Art Mode first, unless `wake: false` |
| `samsungtv_smart.art_set_auto_rotation` | Configure auto-rotation (duration, shuffle, category). Alias of `art_set_slideshow` — works on older Frames that don't support the slideshow API. Powers the TV on into Art Mode first, unless `wake: false` |
| `samsungtv_smart.art_restart_app` | Stop and relaunch the TV's built-in Art Mode app. Last resort for a Frame whose art app has stopped answering — see below |
| `samsungtv_smart.art_recover` | Press `KEY_POWER` once to revive a Frame whose Art Mode channel has wedged (it connects, but every art request times out). Refuses when the TV is off or already in Art Mode, since `KEY_POWER` toggles Art Mode on a Frame. For TVs without IP Control, from your own automation — see below |

#### Service Examples

**Select an artwork:**

```yaml
action: samsungtv_smart.art_select_image
target:
  entity_id: media_player.samsung_frame
data:
  content_id: SAM-F0206
  show: true
```

**Upload a local image:**

```yaml
action: samsungtv_smart.art_upload
target:
  entity_id: media_player.samsung_frame
data:
  file_path: /config/www/my_art.jpg
  matte_id: modern_apricot
  file_type: jpg
```

**Batch download thumbnails:**

```yaml
action: samsungtv_smart.art_get_thumbnails_batch
target:
  entity_id: media_player.samsung_frame
data:
  category_id: MY-C0002
  favorites_only: false
  force_download: false
```

**Batch upload a folder (idempotent):**

```yaml
action: samsungtv_smart.art_upload_batch
target:
  entity_id: media_player.samsung_frame
data:
  folder: /config/www/frame_upload
  # skip_unchanged: true   # (default) re-running uploads only new/changed files
  # throttle: 2.0          # (default) seconds between uploads
  # dedup: true            # also skip photos already on the TV (needs thumbnails downloaded)
```

**Configure slideshow:**

```yaml
action: samsungtv_smart.art_set_slideshow
target:
  entity_id: media_player.samsung_frame
data:
  duration: 15min
  shuffle: true
  category_id: 2
```

**Play an Art Store collection** (what the TV's own *Display All* does). Use the
collection's full id — the Frame Art sensor's `current_category_id` while one of
its works is shown:

```yaml
action: samsungtv_smart.art_set_slideshow
target:
  entity_id: media_player.samsung_frame
data:
  duration: 1h
  category_id: STORE22_C0003_SC_477
```

> **Note on Frame generations.** The slideshow feature uses different underlying
> APIs depending on firmware: newer Frames (2024+) use `slideshow_status`, while
> older Frames (≈2020–2021) only support `auto_rotation_status`. The integration
> detects which one your TV speaks on first use and routes automatically, so
> `art_set_slideshow` and `art_set_auto_rotation` are interchangeable aliases —
> use either. `duration` accepts the presets (`3min`, `15min`, `1h`, `12h`, `1d`,
> `7d`) or any integer number of minutes (e.g. `30`, `180`), and `off` stops
> the slideshow; some models reject values outside their supported set. A 2023 Frame
> (QE32LS03C) accepts only the presets: any other duration is refused and it keeps its
> previous interval, which the service response then reports as an `error`. For an
> interval the TV refuses (5 min, 30 min…), let Home Assistant drive the slideshow
> instead: see [Slideshow with a selectable source](Frame_Art_Automations.md#slideshow-with-a-selectable-source). A plain
> number such as `12` becomes the My Collection category `MY-C0012`. On some
> models the read-back can say `off` while a slideshow is in fact rotating, so
> treat it as a hint.

---

## Frame Art Mode

### Overview

Frame TVs can display artwork when not in use. This integration provides full programmatic control over the Art Mode, including artwork selection, brightness, matting, filters, and slideshow settings.

### Content IDs

Artworks are identified by content IDs:

| Prefix | Source |
|---|---|
| `SAM-*` | Samsung Art Store content |
| `MY_F*` | User-uploaded photos |
| `MY-C*` | Categories (MY-C0001=Purchased, MY-C0002=My Photos, MY-C0004=Favorites, MY-C0008=Recently shown). Leave the category empty to list them all. |

### Matte Styles

Format: `type_color`

> ⚠️ Available matte types and colors are **retrieved dynamically from your TV** at startup and vary by model and firmware. The `select.samsung_*_matte_type` and `select.samsung_*_matte_color` entities are populated automatically with the options your TV actually supports. Call `samsungtv_smart.art_get_matte_list` to see the full list for your device.

**Example** (QE55LS03D 2024): `modern_apricot`, `shadowbox_polar`

### Photo Filters

Available filters: `none`, `mono`, `original`, `ink`, `watercolor`, `oil`, `pastel`, `posterize`, `noir`, `quartertone`

### What happens to your image

Frame TVs are strict about what they accept, and a rejected upload usually
fails as a grey rectangle rather than an error. Every upload — from the
`art_upload` and `art_upload_batch` services, the upload card and the gallery
card alike — is therefore normalised first:

- **Converted to baseline JPEG** (never progressive), 4:2:0 chroma, quality 92.
  Maximum quality was tried and the TVs refuse it.
- **Fitted to your panel's resolution**, read from the `screen_resolution`
  attribute — so 8K panels are not downscaled to 4K, and **portrait images keep
  their orientation** instead of being fitted to a landscape box.
- **EXIF orientation applied, then all metadata stripped.** Photos that
  appeared rotated on the TV no longer do.
- **HEIC/HEIF accepted.** Photos straight from an iPhone work without
  converting them first.
- **Colours converted to sRGB** from the photo's embedded profile. Phone
  photos are often Display P3, and the Frame shows every image as sRGB: sent
  as they were, they looked washed out next to the same photo sent by the
  SmartThings app.

Uploading does **not** change what is on screen: it never switches the TV into
Art Mode, and never pulls it away from the input you are watching. The artwork
is added to the Frame's library, exactly as the SmartThings app does it.

### Folder sync

Keeps a folder of images mirrored to the Frame's **My Photos**, with no
automation: put photos in a folder (a NAS share, a media folder) and the Frame
shows them. Opt-in, under **Options → Folder sync** (advanced options), per TV.

While the TV is in Art Mode, the folder is checked every *N* minutes (default
5):

- new and changed images are uploaded, through the same path as every other
  upload (see [What happens to your image](#what-happens-to-your-image)) and
  with the matte you choose;
- art whose file has left the folder is deleted from the TV;
- art someone deleted on the TV is uploaded again.

Each image is sent with **the date the photo was taken** (EXIF), or the file's
modification time when it has none, so the Frame shows and sorts it by that
rather than by the day it was synced. Art synced before 9.14.0 keeps the sync
date: run the service with `redate_existing: true` to re-send it with its photo
date. That gives each re-sent image a new content id, so selections,
favourites and automations that refer to the old id lose it.

What was uploaded is remembered in Home Assistant's own storage, not in the
folder, so a **read-only folder** works (an NFS/SMB share mounted read-only,
for example). The folder is polled rather than watched, because file-change
notifications don't cross NFS/SMB. Uploads are spaced 3 s apart, and two passes
never overlap.

| Option | What it does |
|---|---|
| **Folder** | Absolute path, e.g. `/media/Frame` or `/share/Frame`. Must exist when you save. |
| **Matte** | Matte for uploaded images (`none` = no matte). |
| **Portrait images** | `none` (default): sent as they are, and without a matte the Frame zooms them to the screen width, cutting off top and bottom. `blur`: sent whole, centred on a full-screen image with a blurred, darkened copy of the photo at the sides. `black`: the same with black bars. Applies to photos whose orientation differs from the Frame's (portrait photos on a landscape-hung Frame, landscape photos on a portrait-hung one) and to square photos. Meant for matte `none`: with a matte the fill is skipped, since the photo would only show smaller inside it. Changing it re-uploads only the images it changes. |
| **What to delete** | `synced` (default): only art this feature uploaded is ever deleted. `all`: **every My Photos image that is not in the folder is deleted**, including photos you sent from your phone or the SmartThings app, so the TV shows exactly the folder. |
| **Slideshow** | `keep` (default) leaves the TV's slideshow alone. An interval (3 min … 7 days) keeps the TV's own My Photos slideshow on, re-applying it if it was turned off or changed, and brings the TV back to a synced photo if it fell back to a built-in artwork (which it does when the image on screen is deleted). |
| **Shuffle** | Slideshow in random order. |
| **Check every** | Minutes between passes (1–1440, default 5). |

> ⚠️ **`all` cannot be undone.** Photos that exist only on the TV (sent from
> the phone) are deleted for good. Keep the default `synced` unless the folder
> really is the only source of your My Photos.

**When the folder is unavailable, nothing is deleted.** A pass stops without
touching the TV if the folder is missing or unreadable, **or empty**: a share
that is down usually leaves its mount point behind, empty, and that must not
read as "every photo was removed". It also stops if the TV doesn't return its
artwork list. The next pass after the share is back carries on as if nothing
happened. To empty the TV, turn folder sync off and delete by hand.

`samsungtv_smart.art_folder_sync` (on the Frame's `media_player`) runs a pass
right away. Like the upload services, it powers the TV on if it is in standby,
but never switches it into Art Mode or away from what you are watching. With a
response variable it
returns `folder`, `files` (images found), `uploaded` and `deleted` (content
ids), `failed` (file names) and, when the slideshow option is set,
`slideshow` (`set`, `unchanged`, `art_mode_off` or `error`). A pass that
stopped returns an `error` saying why.

### Thumbnail Downloads

Thumbnails are automatically organized and saved to a **per-TV** directory keyed
by the config-entry ID:

```
config/.storage/samsungtv_smart/frame_art/{entry_id}/
├── current.jpg  ← currently displayed artwork
├── personal/    ← user-uploaded photos (MY_F*)
├── store/       ← Samsung Art Store (SAM-*)
└── other/       ← everything else
```

**They are private.** Up to 9.5.20 they were written under `config/www/frame_art/`,
which Home Assistant serves at `/local/` **without asking anyone to log in**: anyone
who could reach your Home Assistant and knew the path could download your own
photos (Spook 5.12 flags this as *"Files anyone can download"*). Since 9.6.0 they
live outside `www`, and existing files are moved there automatically on the first
start; the old `www/frame_art` folder is removed once empty.

Dashboards reach them through the integration's own endpoint,
`/api/samsungtv_smart/art/{entry_id}/<file>?token=…`. The token is random, one
per TV, and made anew at each Home Assistant restart, the same way the camera
and media player image proxies work: a plain `<img>` loads the picture, and a
URL that leaks stops working at the next restart. Use the URLs the integration
gives you rather than building them:

- `current_thumbnail_url` on `sensor.<tv_name>_frame_art` — the artwork on screen;
- `file_urls` on the Frame Art folder sensors (`…_personal`, `…_store`, `…_other`)
  — one URL per file, in the order of `file_list`. The bundled
  `folder-gallery-card` uses it automatically with `folder_sensor:`;
- `thumbnail_url` in the result of `art_get_thumbnail`.

A hard-coded `/local/frame_art/...` URL in a dashboard stops working: switch it
to one of the above.

**A camera of the artwork on screen.** Each Frame TV gets a
`camera.<tv_name>_current_artwork` entity, which serves `current.jpg` through
Home Assistant's camera proxy: use it in picture cards, notifications or
HomeKit. It replaces the cameras people set up by hand on the old file, which
no longer find it:

- a **Local File** camera on `/config/www/frame_art/<entry_id>/current.jpg`:
  use the new camera, or change its file path to
  `/config/.storage/samsungtv_smart/frame_art/<entry_id>/current.jpg`;
- a **Generic Camera** on `/local/frame_art/<entry_id>/current.jpg`: use the new
  camera (the new URL carries a token that changes at each restart, so it
  cannot be typed into a Generic Camera).

Home Assistant raises a repair (Settings → Repairs) naming any such camera, and
clears it once none is left.

**A Folder Watcher on the old folder** (`/config/www/frame_art/...`) watches a
folder that is gone, and its folder cannot be changed after it is created.
Since 9.6.2 a repair names it too. If it only refreshed a gallery, delete it: the
integration's folder sensors follow the new folder on their own. If an
automation needs it, delete it and add it again under
`/config/.storage/samsungtv_smart/frame_art/`, after adding that path to
`allowlist_external_dirs`.

**Smart caching**: thumbnails are only downloaded once. Subsequent calls to
`art_get_thumbnail` or `art_get_thumbnails_batch` skip files that already exist,
making batch operations fast on repeat runs. Use `force_download: true` to
override.

**Resilient `current.jpg`**: if a live thumbnail fetch for the current artwork
fails (a transient TV/WebSocket hiccup), the integration reuses a previously
downloaded copy of that artwork as `current.jpg` instead of showing an error
placeholder. (Contributed by @prestonmcafee.)

`current.jpg` only ever shows the artwork on screen. Some TVs take a minute or
more to serve the thumbnail of an Art Store artwork: until it arrives there is no
picture, rather than the previous artwork's.

### Artwork Identification

*Opt-in.* Identify the artwork currently on the Frame and show its **title,
artist, date and a short bio** — in the viewer's language — via a two-stage,
cache-first pipeline: a **reverse image search** (Google Cloud Vision) proposes
candidates from the real web, then an **LLM** (Anthropic / OpenAI / Gemini)
confirms only a genuine match against the image (so it doesn't hallucinate on
obscure works, and identifies photographs too).

**Enable it** under **Settings → Devices & Services → your TV → Configure →
Art Identification**: turn it on, paste a Google Vision API key, pick the LLM
provider and paste its key. Keys are stored in the config entry, never in YAML.

Once a provider and key are saved, the **Model** field becomes a dropdown of
the models your key can actually use, read live from the provider — so a model
the provider retires no longer breaks identification silently. It stays
free-text-capable for a brand-new model or a fine-tune, and **leaving it blank
picks the best available model automatically**.

Reverse image search fails more often than you would expect on artwork, so when
it returns nothing usable the model may identify a piece it recognises on its
own. Those answers are capped at **confidence 0.6**, so the attribute stays
meaningful: above 0.6 means corroborated by the web, at or below means the
model recognised it unaided.

Once enabled, **`sensor.<tv>_art_metadata`** identifies each artwork
automatically as it changes (debounced) and exposes the metadata as attributes,
including a `translations` map with **5 languages** (`en`, `fr`, `es`, `it`,
`pt-BR`) so each viewer can read it in their own UI language. A ready-to-use
Lovelace card (plain and per-viewer-language variants) is in
`RELEASE_NOTES_8.4.0.md`. There is also a manual `samsungtv_smart.art_identify`
service (returns the metadata; `force: true` bypasses the cache).

Results are cached per artwork (by the stable `SAM-*` Art-Store id, or by image
content for personal uploads), so identification runs once and is then instant
and free. Google Vision is free under ~1000 requests/month; the LLM is rarely
called thanks to the cache. Personal-photo identification is off by default.

## See Also

- **[Frame Art Gallery Guide](Frame_Art_Gallery.md)** - Interactive Lovelace galleries
- **[Frame Art Guide](Frame_Art.md)** - Complete service documentation
- **[Frame Art Automations Cookbook](Frame_Art_Automations.md)** - [How do I…?](Frame_Art_Automations.md#how-do-i) index: presence, music, brightness, slideshows, AI-chosen mattes, curated selections, two Frames
- **[Frame dashboard example](examples/frame_art/lovelace-sections.yaml)** - A complete one-TV page (sections view) built from those recipes
---

## Automations & Tips

### Wake-on-LAN with delayed command

Samsung TVs may need a moment to become responsive after WOL. Use a delay in automations:

```yaml
automation:
  - alias: "Turn on TV and switch to HDMI 1"
    trigger:
      - platform: ...
    action:
      - service: media_player.turn_on
        target:
          entity_id: media_player.samsung_tv
      - delay: "00:00:08"
      - service: media_player.select_source
        target:
          entity_id: media_player.samsung_tv
        data:
          source: HDMI 1
```

### Preventive maintenance (integration reload)

To prevent WebSocket connection saturation over time, you can schedule a periodic reload:

```yaml
automation:
  - alias: "Reload SamsungTV integration nightly"
    trigger:
      - platform: time
        at: "03:00:00"
    action:
      - service: homeassistant.reload_config_entry
        target:
          entity_id: media_player.samsung_tv
```

### Art Mode automation on TV off

```yaml
automation:
  - alias: "Enable Art Mode when TV turns off"
    trigger:
      - platform: state
        entity_id: media_player.samsung_frame
        to: "off"
    action:
      - service: switch.turn_on
        target:
          entity_id: switch.samsung_frame_art_mode
```

### Picture mode follows SDR / HDR

Many TVs keep one picture mode for SDR and HDR. To use, say, *Standard* for SDR and
*FILMMAKER MODE* for HDR, watch the **Picture mode** diagnostic sensor
(`sensor.<tv_name>_picture_mode`, IP Control). It shows the raw mode the TV reports, and
the TV adds `HDR` while HDR content plays: `StandardHDR`, `FilmmakerModeHDR`. The media
player's `picture_mode` attribute shows the display name, without that suffix.

Two quirks were measured on a 2020 Q95T (#451), and older sets may share them:

- **A transitional value after a mode change.** The TV first reports the SDR variant,
  then the correct one 3–5 s later. Wait about 10 s, with `mode: restart`, before acting
  on a reading.
- **HDR → SDR is not reported on its own.** When the content goes back to SDR, the
  sensor keeps the `…HDR` value until a picture-mode command arrives. Sending the mode
  that is already set is enough, with no visible change. The automation below does that
  when the source player pauses, goes back to its menus or changes title.

On TVs that report HDR → SDR by themselves, the `check` triggers are simply never
needed. This automation was contributed by [@medapayne](https://github.com/medapayne)
for an Apple TV with *Match Dynamic Range*:

```yaml
alias: Picture mode follows SDR / HDR
mode: restart
triggers:
  - trigger: state
    entity_id: sensor.<tv_name>_picture_mode
    not_to: [unavailable, unknown]
    id: mode
  - trigger: state
    entity_id: media_player.apple_tv
    to: [paused, idle, standby, "on"]
    for: { seconds: 3 }
    id: check
  - trigger: state
    entity_id: media_player.apple_tv
    attribute: media_title
    id: check
conditions:
  - condition: state
    entity_id: media_player.<tv_name>
    state: "on"
actions:
  - delay: { seconds: 10 }  # let the transitional value settle
  - variables:
      mode: "{{ states('sensor.<tv_name>_picture_mode') }}"
  - choose:
      - conditions: "{{ mode.endswith('HDR') and not mode.startswith('FilmmakerMode') }}"
        sequence:
          - action: samsungtv_smart.select_picture_mode
            data: { entity_id: media_player.<tv_name>, picture_mode: "FILMMAKER MODE" }
      - conditions: "{{ mode == 'FilmmakerMode' }}"
        sequence:
          - action: samsungtv_smart.select_picture_mode
            data: { entity_id: media_player.<tv_name>, picture_mode: "Standard" }
      # Older sets only: re-send the current mode so the TV reports the real signal.
      - conditions:
          - condition: trigger
            id: check
          - "{{ mode == 'FilmmakerModeHDR' }}"
        sequence:
          - action: samsungtv_smart.select_picture_mode
            data: { entity_id: media_player.<tv_name>, picture_mode: "FILMMAKER MODE" }
```

Use the `picture_mode` values your TV accepts; they are the names `select_picture_mode`
already works with on your set.

---

## Troubleshooting

### Integration not appearing in Add Integration

Custom integrations installed via the Marketplace (or HACS) do not appear under branded groups (e.g. "Samsung") in the Add Integration search. Use the badge in [Integration Setup](#integration-setup) to open the config flow directly, or search for `samsungtv` (not `samsung`) in the search box.

If the config flow still fails with *"This integration cannot be added from the UI"*, the most likely cause is that the integration files are missing from disk despite the store showing it as installed — a known issue when migrating from ollo69 (same domain, same folder name).

**Verify files are present:**
```bash
ls /config/custom_components/samsungtv_smart/
```

If the folder is missing or empty, redownload it — Marketplace: open the **SamsungTV Smart** entry → ⋮ → **Redownload**; HACS (HA < 2026.11): HACS → SamsungTV Smart → ⋮ → **Redownload** — select the version explicitly, then restart Home Assistant.

If the folder exists but the flow still fails, enable DEBUG logging and check for errors on startup:
```yaml
# configuration.yaml
logger:
  default: warning
  logs:
    custom_components.samsungtv_smart: debug
```

### TV not found during setup

- Make sure the TV is on and connected to the same network as Home Assistant.
- Ensure the TV's IP address is correct and reachable (`ping <ip>`).
- Disable any VLANs or firewall rules blocking ports **8001** and **8002**.
- Note that *reachable ports are not enough*: Samsung's local pairing also needs HA and the TV on the **same subnet / VLAN** — see the next entry.

### Setup wizard loops forever — `ms.channel.timeOut` on 8002 / `ms.channel.unauthorized` on 8001

Symptom: the setup wizard never completes and just loops, the TV **never shows a
pairing / permission popup**, and the log repeats:

```
[samsungtv_smart] Try to configure SamsungTV <ip> using port 8002
[api.samsungws] {'event': 'ms.channel.timeOut'}
[samsungtv_smart] Try to configure SamsungTV <ip> using port 8001
[api.samsungws] {'event': 'ms.channel.unauthorized'}
[samsungtv_smart] Web socket connection to SamsungTV <ip> failed
```

SmartThings authentication succeeds (the TV is discovered and controllable via
SmartThings), and a manual `curl`/`nc` to ports **8001/8002** returns an
HTTP 101 handshake — so the ports *look* reachable. Yet the local pairing is
refused on every authentication method (OAuth2, Integration Link, local only) and on
every TV model/firmware.

**Cause: Home Assistant and the TV are on different subnets / VLANs.** Samsung's
local WebSocket pairing does not work across subnets even when routing and
firewall rules allow the traffic and the ports are reachable — the TV closes the
connection with `timeOut`/`unauthorized` instead of prompting. This is a Samsung
limitation, not an integration bug, and it is
[documented for the core Samsung TV integration too](https://www.home-assistant.io/integrations/samsungtv/#subnetvlan-restrictions).

**Fix (either one):**
- Put Home Assistant and the TV on the **same subnet / VLAN**, then re-run setup.
- If you must keep them segmented, add a **SNAT / IP‑masquerade** rule on the
  router so traffic to the TV is presented with a source address on the TV's own
  subnet (e.g. the router/gateway IP). On pfSense/OPNsense this is an outbound
  NAT rule for the HA → TV flow; the pairing popup then appears and setup
  completes. A reporter with HA on `10.x` and the TVs on `192.168.x` confirmed
  this fixed it immediately ([#323](https://github.com/TheFab21/ha-samsungtv-smart/issues/323)).

> The built-in SmartThings integration keeps working across subnets because it
> talks to the **cloud**, not the TV's local WebSocket — so SmartThings working
> while this integration's pairing fails is the classic signature of this issue.

### TV accepts pairing but integration shows unavailable

- The first pairing token is stored in the config entry. If the token is rejected, delete the integration and re-add it — the TV will prompt again for pairing.
- Make sure you **Accept** the pairing request on the TV screen within the timeout window.

### WebSocket connectivity issues / TV becomes unresponsive

Samsung TVs have strict limits on simultaneous WebSocket connections. If the integration creates too many connections without properly closing them, the TV's SmartThings service can become saturated.

Signs of this issue:
- TV stops responding to commands
- Logs show repeated `WebSocketProtocolException` or connection refused errors
- Issue resolves temporarily after a TV restart

Mitigations built into this fork:
- Proper handling of invalid WebSocket close opcodes
- Active connection cleanup to prevent zombie connections
- Use the **nightly reload automation** above as a preventive measure.

### Power off only switches Art Mode (Frame 2024+)

**Symptom:** turning `switch.<tv_name>_power` (or the media player) off makes a Frame leave Art Mode and show the home screen, or go *into* Art Mode, instead of going to a black-screen standby. The log shows `Sending key KEY_POWER` twice, about 3 s apart.

**Why:** with neither IP Control nor SmartThings, the only power-off left is the remote's `KEY_POWER`, held for 3 s over the WebSocket. On 2024 and newer Frames the TV reads that key as **TV ↔ Art Mode**, however long it is held, so it never reaches standby. Older Frames and non-Frame TVs do go to standby with it. The integration logs a warning the first time this happens.

**Fix — pair IP Control:**
1. On the TV: **Settings → All Settings → Connection → Network → Expert Settings → IP Remote** → on. On a 2026 Frame this option is only available once **Power On with Mobile** (same menu) is on.
2. With the TV **on in normal viewing (not Art Mode)**: **Settings → Devices & services → SamsungTV Smart → ⋮ → Reconfigure → IP Control**, tick **Pair now** and accept the prompt on the TV. Leave **Enable IP Control** on; *Switch Art Mode over IP Control* is not needed for power.

Power off then sends IP Control `powerOff`, from TV or Art Mode, and is only trusted once the TV reports `powerOff`; otherwise it falls back to SmartThings, then the remote. If pairing says port 1516 is unreachable although IP Remote is on, this model has no IP Control server, and SmartThings is the only remaining real power off.

### Art Mode won't turn on from standby (some 2020 Frames)

Symptom: an automation (or the Art Mode switch) tries to turn a Frame on from
standby and it never wakes — the log repeats, once per attempt:

```
[switch] TV is off, turning it on first...
[api.samsungws] Sending key KEY_POWER
[api.samsungws] {'event': 'ms.channel.unauthorized'}
[switch] Cannot activate Art Mode on <name>: TV is not reachable
```

…yet Art Mode works fine once the TV is **already on** (it activates over IP
Control).

Cause: on some ~2020 Frames the **remote-control WebSocket channel cannot
authorize at all** — the TV rejects the token on both the plain `8001` and the
secure `8002` channel (the firmware never brings up the `8002` TLS vhost). The
`KEY_POWER` wake key travels on that channel, so it can never wake these sets,
and a re-pair does not help — there is simply no working secure remote channel
to hold a token. This is model/firmware-side, not the integration.

What to do:
- Set **Configure → Power on method** to **SmartThings** (most reliable for a
  Frame that leaves the network in standby; **Wake-on-LAN** also works if the
  magic packet reaches the TV). These wake paths do **not** need the remote
  WebSocket token.
- From 8.8.21 the integration no longer mistakes a rejected `KEY_POWER` for a
  successful one, and **falls back to the configured wake method** whenever the
  remote channel is not actually up. Previously `KEY_POWER` reported "sent" as
  soon as the frame was written — the TV's `ms.channel.unauthorized` arrives
  afterwards and never reached that result — so on a reachable-but-rejecting set
  the wake method was never reached and the **Power on method** option had no
  effect. Normal TVs, where the channel is connected, are unaffected.

Once the TV is awake, Art Mode activation itself uses IP Control and works
normally.

### Art Mode said ON but the screen stayed dark

Before 8.15.2 a wake the TV ignored could end with the switch showing Art Mode
**ON** over a dark panel, and the remaining attempts abandoned. Two things
allowed it, and both are fixed:

- the readiness check asked the **art channel**, and a Frame in standby answers
  it — so the integration logged `TV ready after 1 seconds` one second after a
  power-on the TV never acted on;
- `get_artmode` on a sleeping Frame returns its **stored** art flag — what it
  will show when it wakes, not what is on screen — and that was taken as proof
  Art Mode was already live.

The TV's power state now has to agree before either counts, so a wake that did
not land ends the way it should:

```
Art Mode ON for <name>: the TV did not answer within 20s of the power-on request
(likely in deep standby / off the network) — art mode deferred until it is back online
```

The switch stays off, and the art-mode request is re-applied by itself once the
TV reports in.

If you see that line often, the **wake** is what needs fixing, not Art Mode: the
magic packet is not reaching the TV, or its Wi-Fi has dropped. Raise **WOL
repeat count** (Configure → Advanced Options) when the packet is merely being
lost — and note that one reported TV needed two separate bursts before it
answered at all, so calling `media_player.turn_on` twice a few seconds apart in
the automation is a fair workaround while the network side is sorted out.

### Recurring "IP Control state read failed" / "Host is unreachable" errors

If your log shows repeated errors like this, spaced minutes apart, for a TV that is otherwise powered on and working:

```
Error fetching IP Control state <name> data: IP Control state read failed:
transport failure talking to <ip>:1516: [Errno 113] Host is unreachable
Error fetching IP Control state <name> data: IP Control state read failed:
transport failure talking to <ip>:1516: timed out
```

These are network-layer errors (the TV briefly becomes unreachable at the IP
level), not something the integration can retry around — it just means the
TV's network connection dropped for a moment.

The most common cause is a **DHCP lease renewal hiccup**: even with a DHCP
reservation, a short or unstable lease can cause brief unreachability when it
renews. The fix is to **configure a fully static IP on the TV itself**
instead of relying on a router-side reservation:

- On the TV: **Settings → General → Network → Network Status/Settings → IP Settings → Manual**, and enter the IP, subnet, gateway and DNS yourself.

This removes DHCP renewal from the equation entirely. If the errors persist
after switching to a static IP, also check the network switch port the TV is
plugged into (port resets, re-negotiation, rising CRC/error counters point to
a cabling/port issue rather than the integration).

### "Host is unreachable" / connection-failure logs only when the TV is OFF

If the errors above happen **only while a TV is powered off** (and stop once it's
on), this is expected behaviour for some Frames — **not** a bug or a network
problem.

Older Frames (notably the **2020 and 2021** models) **drop off the network
entirely in standby**: their network chip powers down, so they stop answering
*everything* incoming — ping, IP Control (port 1516) and the Art WebSocket. From
the integration's side that's indistinguishable from "the TV is simply off", so a
read failure there just means the TV is off. (2024+ Frames keep their network
interface alive in standby and still answer a ping, so they don't show this.)

You can confirm which case you have: with the TV off, `ping <tv-ip>` from any
machine. No reply → that TV goes fully off the network in standby, and the
off-state log lines are normal.

Recent versions already keep this quiet: while a TV is off, IP Control transport
failures and Art channel connection failures are logged at **DEBUG** (with at most
a single INFO line), not ERROR/WARNING — so real problems still stand out.

**"Then how does Home Assistant turn it back on if it's off the network?"** — it
doesn't *reach* the TV, it *pushes* a wake signal, and neither path needs the TV
to be reachable:

- **SmartThings (cloud):** even in deep standby the TV keeps an *outbound*
  connection to Samsung's cloud (an always-on part, separate from the main
  network stack). The power-on command goes to the SmartThings cloud, which pushes
  it down that channel.
- **Wake-on-LAN:** the network card's WoL engine listens for a magic packet at the
  Ethernet level even while the OS network stack is down; a magic packet expects no
  reply, so it works on a TV that won't answer a ping.

Set the wake method per TV with the **Power On Method** option (Wake-on-LAN by
default; SmartThings or IP Control also available).

### SmartThings features not working

- Verify your API key/token has `Devices` permissions.
- Check that your TV is registered and visible in the SmartThings app.
- For OAuth2: confirm your Developer Portal app is still active and has the correct scopes (`r:devices:*`, `x:devices:*`).

### SmartThings stops working: "Forbidden" in the log

```text
[192.168.1.50] Error updating SmartThings status: Forbidden
media_player.your_tv - SmartThings refused this device 3 times in a row (Forbidden).
```

It has two causes, and which TVs are refused tells them apart.

**Every TV on the account is refused → the account has no SmartThings API
plan.** From **15 December 2026** Samsung deactivates the API keys of owners
who have not chosen a paid plan (see
[SmartThings Authentication](#smartthings-authentication)). With two or more
SmartThings TVs, the integration recognises it and says so in the
notification. Choose a plan in the SmartThings Developer Center, or stop using
SmartThings: **Reconfigure → Authentication → No SmartThings (local only)**,
then set *Power On Method* to Wake-on-LAN or IP Control. With a single TV the
notification names both causes.

**Only this TV is refused, others on the same credentials work → the stored
SmartThings device id no longer belongs to your account**, not a wrong key or
token.

It happens when the TV re-registers under a new id: a **mainboard repair or
replacement**, a **factory reset**, being **removed and re-added** in the
SmartThings app, or a change of owning account.

What the integration does on its own:

- local control (power, keys, sources, Art Mode) keeps working throughout — only
  the cloud-only values pause;
- after three refusals it **slows SmartThings polling to once every 5 minutes**
  instead of every few seconds, and raises a notification explaining the cause;
- both clear themselves the moment a poll succeeds, so a fix is picked up without
  a restart.

To fix it:

1. If the TV was just repaired or reset, **link it in the SmartThings app first**.
   Home Assistant has nothing to select until it appears there.
2. Open **Settings → Devices & Services → Samsung TV Smart → Reconfigure →
   SmartThings device** and pick the TV again.

Your entities, history and automations are preserved — unlike deleting and
re-adding the integration.

### SmartThings: "Quota exceeded" or "flagged this client as problematic"

```text
media_player.your_tv - SmartThings refused the request (quota): Quota exceeded.
Holding SmartThings off for 300s; see the notification
```

Since Samsung's paid API plans, SmartThings answers some requests with a
refusal that is about the **account**, not the TV. From Home Assistant 2026.12
(pysmartthings 4.1.0) the integration tells them apart:

| SmartThings answers | Meaning | What the integration does |
|---|---|---|
| **402 Quota exceeded** | The account has no plan with API quota left, or used it up | Stops calling SmartThings for 5 minutes at a time, raises a notification linking [Samsung's plans page](https://developer.smartthings.com/console/service-integrations/manage-plans) |
| **418 flagged this client as problematic** | Samsung blocked the API client | Same hold and its own notification |
| **429 Rate limit exceeded** | Too many calls in a short time | Waits a minute, no notification |
| **5xx server error** | SmartThings' own trouble | Retries on the next poll, logged at debug only |

The power and light sensors follow the same hold, so nothing keeps calling a
quota that is already gone. Local control (power, keys, sources, Art Mode) is
not affected, and everything resumes, notification cleared, at the first
answer. If you do not want a plan: **Reconfigure → Authentication → No
SmartThings (local only)**.

### OAuth2 — "Token refresh failed"

If the SmartThings OAuth token can no longer be refreshed, the integration raises
an alert in **Settings → Repairs** ("SmartThings authentication failed for …")
explaining the cause and pointing you to the fix. The alert clears automatically
once authentication is restored. To recover:

1. Check internet connectivity from Home Assistant.
2. Verify your OAuth app is still active by running `smartthings apps` in the SmartThings CLI.
3. Re-authenticate: go to **Settings → Devices & Services → Samsung TV Smart → Reconfigure**.

A refresh token can become invalid if it is revoked, expires, or is rotated by
SmartThings (which can happen after repeated re-authentication). Reconfiguring
issues a fresh token pair.

### Source list empty on Frame 2024 TVs

The SmartThings `supportedInputSources` attribute returns empty on some 2024 Frame TV models. This fork automatically falls back to a REST API call (`samsungvd.mediaInputSource`) to retrieve the full source list with custom names. If sources still appear missing, check that SmartThings is properly configured and the TV is reachable.

### Picture mode not updating after change

SmartThings caches the picture mode value. This fork automatically sends a `refresh` command after any `setPictureMode` call to force the TV to report the new value. If the `select` entity still shows a stale value, wait a few seconds for the next poll cycle.

### Picture mode with AI Mode on

With AI Mode on, the TV's own Picture Mode menu offers two entries and nothing
else — **AI Optimised**, which adapts to the room and the content, and **AI
Customisation**, which keeps your saved settings per kind of content. The
traditional modes come back only when AI Mode is switched off. The select
follows that, with one difference you can see in its attributes:

| TV menu | Option | What the TV reports | Can the integration set it? |
|---|---|---|---|
| AI Optimised | `intelligent` | `Intelligent` | Yes, where the TV accepts the name |
| AI Customisation | `ai_customization` | `Gen_589828`, `Gen_589829`, … | Only while it is already the current mode |

AI Customisation has no name of its own over IP Control: the TV reports a
generated id, and that id follows **what is on screen**, not the app. Measured
on a Frame Pro (`26_RSM_FTV`): `Gen_589828` while SDR video plays in any of
three apps, `Gen_589829` on 4K HDR, `Gen_327705` on the home screen and during
the seconds between two apps. They are all reported as the one
`ai_customization` option, with the raw id kept on the entity:

```yaml
# select.lounge_tv_picture_mode
state: ai_customization      # shown as "AI Customization" in the UI
tv_picture_mode: Gen_589828  # what the TV reported for the content on screen
```

The TV takes back only the id it is reporting at that moment — another one,
for a screen that is not up, answers `-32002`. So AI Customisation reads
correctly here but there is no value that switches *into* it; turn it on from
the TV's AI Mode settings. Selecting it says as much rather than failing with
a bare error.

`Intelligent` is accepted on that Frame Pro and refused with `-32002` on a
Frame 2024 and a 2026 S95H, which have no AI Mode. The AI Mode switch itself
is not reachable over `pictureModeControl`, so a traditional mode chosen while
AI Mode is on is for the TV to refuse.

> Before 8.15.2 every generated id was reported as `Intelligent`. That showed
> AI Customisation under AI Optimised's name, and picking that option moved the
> TV from one to the other.

### Picture mode does not change the TV at all

The error now names the response SmartThings gave for every attempt, and the
code tells you where the problem is:

| response | meaning | what to do |
|---|---|---|
| **422** Unprocessable Entity | that capability does not exist on your model | nothing — the other capability is tried automatically |
| **429** Too Many Requests | rate limited | wait a minute; avoid changing mode repeatedly in quick succession |
| **409** Conflict on *every* attempt | the cloud will not deliver commands to your TV | see below |

Also look for this warning, which is the decisive one:

```text
SmartThings accepted refresh/refresh but the TV did not execute it (result: FAILED)
— the TV is registered in the cloud but the cloud cannot reach it.
```

**A `FAILED` result, or a 409 on every attempt, is not an integration problem.**
It means Samsung's cloud has your TV registered but cannot talk to it, so it
serves the last state it knows while accepting and dropping every command. The
tell-tale signs: nothing works from the **SmartThings mobile app** either, and
changes made on the TV with its own remote never appear in Home Assistant.

The usual cause is the TV's own internet access being filtered — Pi-hole,
AdGuard Home or a router blocklist catching Samsung's cloud endpoints as
"telemetry". To check:

1. In your DNS filter's query log, filter by the TV's IP address and look for
   **blocked** entries.
2. Allow `*.samsungcloudsolution.com`, `*.samsungcloudsolution.net`,
   `*.samsungiotcloud.com`, `*.samsungosp.com` and `*.samsungqbe.com`.
3. **Power-cycle the TV at the mains** — a standby toggle is not enough, the
   cloud connection is only re-established on a cold boot.

Picture mode is set locally first when IP Control is paired: `pictureModeControl` applies it in one call and echoes the result (a Frame 2024 and a 2026 S95H both do; a TV without the method, or a mode the current input does not offer, falls through). After that comes the SmartThings command, and as a last resort a WebSocket remote key is sent straight to the TV, which works on TVs that honour those keys regardless of SmartThings. `FILMMAKER MODE` and `Natural` have no dedicated key, so without IP Control they are cloud-only.

Input switching and sound mode go local first too, over the TV's quick-settings channel (no pairing needed, the same channel that lists the picture modes): an input is matched by its id (`ST_HDMI3`, `KEY_HDMI3` → `HDMI3`) or its name, which matters on a Frame 2024 whose IP Control has no input switch. When the channel is closed or the TV does not offer the input or mode, the SmartThings / remote-key path runs as before.

Apps come from the TV's home screen over the same channel when the remote channel lists none (a Frame 2024 never answered its app-list request, which left the source list without apps): each web-app tile carries its Tizen id, so the apps join the source list and a plain launch opens them locally, with the remote-channel launch as the fallback. A deep link or an explicit launch method keeps the remote channel.

While one of those apps is on screen, the media player's picture is the app's own icon, fetched from the TV over the same channel (each tile names its icon file and the TV returns it, a 152x152 PNG), once per app and kept in memory. Your local logos and the bundled ones still come first; the online logo match is only the last resort.

### Frame Art services not working

- These services require a Samsung **Frame** TV with Art Mode capability.
- Make sure the TV is on (not just in Art Mode).
- Check that port **8002** (encrypted WebSocket) is not blocked.

### Art Mode fails briefly after TV wakes from standby

When the TV wakes from standby (e.g. via an automation), the WebSocket connection needs a short time to re-establish before the Art API becomes available. This is normal — the integration will self-recover within a minute. If you experience consistent failures in morning automations, add a 60–90 second delay after the TV turns on before triggering Art Mode commands.

A Frame that has just woken also tends to **swallow the first art-mode write
outright and answer the second one late** — measured on a QE55LS03D at 6.4 s
to the `art_mode_changed` broadcast and 8.05 s to the reply, both past the
5 s request budget. Since 8.13.1 the integration retries the write (more
often after a power-on) and accepts a late broadcast as proof that it took,
instead of reporting `Failed to activate Art Mode` after a single attempt.

### Art Mode no longer toggles, even with the TV's own remote

A Frame can reach a state where nothing switches Art Mode any more: not Home
Assistant, not SmartThings, and not the power button on the TV's own remote —
pressing it takes you back to the Art Mode menu and no further. The
integration's own symptom is the write going out and the panel never
following: `artModeOn was accepted but the panel did not switch to Ambient`,
repeating on every retry.

When the TV's own remote is affected too, the fault is on the TV, not in Home
Assistant. What has usually happened is that the TV's built-in Art Mode app
(`org.tizen.art-app`) is still running but no longer answering. A power cycle
fixes it because it reloads that app.

`art_restart_app` does the same thing without cutting the power: it stops the
app and launches it again.

```yaml
action: samsungtv_smart.art_restart_app
target:
  entity_id: media_player.samsung_frame
data:
  delay: 3   # seconds between the stop and the start; raise it if it comes
             # back in the same state
```

> ⚠️ **Experimental.** The Art Mode app is a *built-in* Tizen app, and some
> models decline to stop one — the TV accepts the command and nothing happens.
> The panel may go dark for the length of the delay. Call the service with
> debug logging on to see the TV's own answer on the control channel. It
> cannot unstick a wedged IP Control `artModeControl` flag — that is a
> different fault, covered in the next section.

On some 2020 Frames `art_restart_app` does nothing, and the one thing that
brings the art app back is a single press of the power key. `art_recover`
does exactly that, safely: it refuses when the TV is off or already in Art
Mode (on a Frame, `KEY_POWER` *toggles* Art Mode, so pressing it then would
turn the panel off), presses once, waits, and returns whether Art Mode came
back. It is meant for TVs without IP Control, called from your own automation
when the Frame Art sensor stops updating.

```yaml
action: samsungtv_smart.art_recover
target:
  entity_id: media_player.samsung_frame
data:
  delay: 6   # seconds to wait before checking whether Art Mode came back
response_variable: recovered
```

If it does not help, in order: power the TV off at the wall for a minute (and
leave it on afterwards long enough for the Art app to self-update), then
**Settings → Support → Device Care → Self Diagnosis → Reset Smart Hub**, then
a factory reset.

#### What puts a Frame in that state

Selecting an input sends key presses over the WebSocket, and the TV then runs
an **HDMI-CEC (Anynet+) negotiation** with whatever sits on that input. A
device that announces itself as the active source during that window is
deciding what the panel shows at the same moment Home Assistant is — and on
some Frames that collision wedges the art app for good.

The reported case was a weekday morning automation that did this with no gap:

```yaml
  - action: media_player.select_source      # 07:18:30 → keys, then CEC negotiation
    data: {source: CINEMA 60}               #            (CINEMA 60 = an AVR on HDMI)
  - action: media_player.play_media         # 07:18:35 → the AVR announces itself
    target: {entity_id: media_player.avr}   #            as the active source
```

A second automation asked for Art Mode a minute later, and the TV refused it
for the rest of the morning — including at a cadence that automation could not
produce, and from the TV's own remote. The refusals outlived their cause, which
is what distinguishes a wedged TV from a merely busy one.

**Since 8.13.0 the integration no longer writes Art Mode into a window it
opened itself**: after a `select_source` that switches an input, art-mode
writes wait up to 15 s for the negotiation to finish. It is a wait, not a
refusal — the write still happens. App launches and channel changes run no CEC
negotiation and are not delayed.

That covers only the half the integration causes. CEC traffic the TV exchanges
with its own devices is invisible from Home Assistant, so **put a gap in the
automation too**: 20–30 s between a `select_source` onto a CEC input and
whatever comes next. If you do not need Anynet+ at all — because Home
Assistant drives the AVR directly — turning it off on the TV (*Settings →
General → External Device Manager → Anynet+ (HDMI-CEC)*) removes the conflict
at the source.

#### Artworks appear long after they were selected

A milder form, seen on a GQ75LS03A: `art_select_image` returned *"no answer from
the TV"* while the Frame Art sensor kept updating, and the artworks appeared on
their own later, one of them 48 seconds after the request. The TV seems to keep
the requests and work through them in order, so selecting again only adds to the
list. Wait a minute; if it keeps happening, power the TV off at the wall for a
minute, which did clear it. `art_restart_app` was tried first on that TV and did
not help, although it reported success.

#### An upload fails while another tool uses the Art channel

Let only one integration or script use the TV's Art channel at a time. On a
QE75LS03B (2022), an upload from Home Assistant got no answer while another
integration was also uploading, and the Art channel stayed silent until the TV
was powered off at the wall. With that integration disabled, the same upload
worked. Since 10.0.0 this integration no longer downloads thumbnails during its
own uploads, but it cannot see what other tools do.

#### The current artwork stays on `SAM-F0222`

`SAM-F0222` is the artwork built into the TV. Some TVs name it as the current
artwork whatever is on screen: seen on a 2026 Frame Pro (QN55LS03HW). According
to the art app's code, one possible reason is a TV that requires a Samsung
account but is not signed in. Since 10.0.0 the integration then keeps the
artwork the TV announced when it was shown. After a Home Assistant restart, or
once Art Mode has been off, that means waiting for the next artwork change. If
it still stays on `SAM-F0222`, download the diagnostics while the TV is in Art
Mode: `frame_art` shows what the TV announced and answered, and whether an
account is signed in.

### IP Control reports Art Mode "on" when it isn't

> [!WARNING]
> **Do not enable *Switch Art Mode over IP Control* unless you know your firmware handles it correctly.** On affected firmwares it can leave **Art Mode completely broken** (detection stuck/flickering, switching unreliable) — and the damage can persist at the TV level, requiring a **factory reset** to recover. This was observed on a **QE55LS03D with firmware 2123**. The option is **off by default**; leave it off and use the WebSocket / Frame Art path, which is unaffected. Power on/off over IP Control is a separate setting and is **not** impacted.

On some Frame TVs the local IP Control (JSON-RPC, port 1516) `artModeControl` flag can **wedge "on"**: it keeps returning `artModeOn` even when the TV is on a real input (e.g. HDMI), so `art_mode_status` is reported as `on` permanently or flickers between `on` and `off`. The flag is wrong at the source — the same value is returned even when querying the TV directly, outside Home Assistant. The actual panel state in that situation is given by `getTVStates.pictureMode` (`Ambient` only while art is really on the panel), and the integration checks the flag against it: a flag that disagrees with the panel on two reads in a row is overruled. Since 8.10.0 that getter is read whenever IP Control is enabled, whatever the Art Mode option says.

This typically appears **after a TV factory reset and re-pairing** of the IP Control channel, and looks like a TV firmware fault.

**Workarounds, in order of preference:**

1. **Keep Art Mode switching off IP Control.** Under **Reconfigure → IP Control**, turn **Switch Art Mode over IP Control** off (this is the default). Art Mode switching then falls back to the WebSocket / Frame Art channel, which is unaffected, and no `artModeOn` / `artModeOff` is sent to the TV. Detection still reads the `artModeControl` getter (since 8.10.0; from 8.7.7 to 8.9.10 this option stopped the getter too), cross-checked against `getTVStates.pictureMode` as described above. Power on/off over IP Control (**Enable IP Control** / the *IP Control* power-on method) keeps working.

   > **Before 8.7.7 this was only half true.** The option disabled the `artModeControl` *getter*, but art-mode switching still sent `artModeOn`/`artModeOff` over JSON-RPC. If you disabled the option on the advice above and still saw Art Mode misbehave, that is why — update to 8.7.7 or later, where "off" stops the art-mode writes. To stop **every** IP Control request to a TV you suspect, reads included, turn off **Enable IP Control** itself.
2. **Factory reset the TV.** If you need IP Control for Art Mode and the flag is wedged, the only known way to clear the stuck `artModeControl` flag on the TV side is a **factory reset of the TV** (Settings → General → Reset), followed by re-pairing. There is no remote/API command that unsticks it.

Once a firmware update reports `artModeControl` correctly again, you can re-enable **Switch Art Mode over IP Control** under **Reconfigure → IP Control**.

---

## Development

Every push and pull request runs the test suite, plus flake8, isort and black
on `custom_components`. The same checks locally:

```bash
python3.13 -m venv .venv && source .venv/bin/activate
pip install -r requirements_test.txt   # pytest and the Home Assistant test harness
pip install -r requirements.txt        # the linters

pytest tests -q                        # the whole suite, about half a minute
flake8 custom_components
isort --check custom_components
black --line-length 88 --check custom_components
```

**Python 3.13 or newer**, which is what `pytest-homeassistant-custom-component`
requires.

Two things in `requirements_test.txt` are worth knowing before you edit it:

- `pycares` is bounded below 5. The `aiodns` that this Home Assistant version
  pulls in calls an API pycares 5 removed, so without the bound
  `import homeassistant` fails before a single test is collected.
- `pytest-timeout` is deliberately **not** listed, although CI passes
  `--timeout`: the test harness already pins it, and asking for any other
  version makes the install unsolvable.

CI passes `--timeout=120 --timeout-method=signal`, so a test that hangs fails
by name with a stack and the rest of the suite still runs. That is worth
copying locally if you are debugging something that waits on an event.

The integration's version lives in `custom_components/samsungtv_smart/manifest.json`
and is bumped in the same pull request as the change it ships.

---

## Credits

This project was a fork of [ollo69/ha-samsungtv-smart](https://github.com/ollo69/ha-samsungtv-smart), itself based on work by [@jaruba](https://github.com/jaruba) and [@screwdgeh](https://github.com/screwdgeh).

Channel logos provided by [jaruba/channel-logos](https://github.com/jaruba/channel-logos) by [@jaruba](https://github.com/jaruba) — used by the media-player logo feature.

Frame Art API based on [xchwarze/samsung-tv-ws-api](https://github.com/xchwarze/samsung-tv-ws-api) (art-updates branch), with contributions from Matthew Garrett and Nick Waterton.

WebSocket library: [websocket-client](https://github.com/websocket-client/websocket-client) / [Xchwarze](https://github.com/Xchwarze).

Code contributions: thanks to [@rudizl](https://github.com/rudizl) for a long run of pull requests — IP Control expert picture and eco settings, uploads fitted to how the Frame hangs, Art Store collections in the slideshow, SmartThings power in diagnostics, entity and service translation keys, the full Bulgarian translation, and many careful fixes across the art, gallery and recorder paths.

Special thanks to [@PrestonMcAfee](https://github.com/PrestonMcAfee) and [@potatosalad](https://github.com/potatosalad) for extensive real-world testing across multiple TV generations and detailed bug reports — many of the 8.0.0 reliability fixes exist because of their feedback.

---

*Licensed under the GNU Lesser General Public License v2.1.*

### External receiver feedback

**External soundbar or receiver status entity** can supply volume and mute from
an existing media player while the TV uses external speakers. No additional
polling is added. Select the actual soundbar or receiver, not a group or an
entity that mirrors this TV; a mirror would create a circular dependency.
Leave the option empty to keep the TV's own readings.
