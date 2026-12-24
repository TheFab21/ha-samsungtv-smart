# 🖼️ Frame Art Mode - Complete Guide

This guide covers all Frame Art Mode features for Samsung Frame TV integration.

---

## Table of Contents

- [Overview](#overview)
- [Requirements](#requirements)
- [Entities](#entities)
- [Available Services](#available-services)
- [Thumbnail Management](#thumbnail-management)
- [Configuration Examples](#configuration-examples)
- [Automation Examples](#automation-examples)
- [Troubleshooting](#troubleshooting)

---

## Overview

Frame Art Mode allows you to:
- 🎨 Display artwork when TV is off
- 📸 Manage personal photos and Art Store images
- 🖼️ Change frame styles (mattes)
- 💡 Control brightness levels
- 🌡️ Adjust color temperature (warm/cool tones)
- ⭐ Organize favorites
- 🎬 Create slideshows and auto-rotation
- 📤 Upload custom images
- 🎭 Apply photo filters

---

## Requirements

### Hardware
- Samsung Frame TV (2018+ models)
- Tested on: QE55LS03D (2024), QE55LS03B (2023), QE55LS03A (2022)
- A non-Frame set that runs the art app: tested on a 2026 Micro RGB
  (MRN75R95HAFXZA, art api_version 6.0.0.0) with **Frame Art on a non-Frame TV**
  enabled in the advanced options (no motion or brightness sensor on that set);
  see the README section of that name

### Software
- Home Assistant 2024.1+
- SamsungTV Smart integration installed

### Network
- TV and Home Assistant on same network
- Stable connection (wired recommended)

---

## Entities

### Switch: `switch.samsung_*_frame_art_mode`

Toggle Art Mode on/off with automatic retry logic.

**Features:**
- 3 retry attempts with exponential backoff
- Automatic TV wake-up if needed
- Real-time state updates

### Sensor: `sensor.samsung_*_frame_art`

Main Frame Art sensor with current status and artwork information.

**State:** Current art mode status (`on`, `off`, `unavailable`)

**Attributes:**
| Attribute | Description |
|-----------|-------------|
| `current_content_id` | Currently displayed artwork ID |
| `current_matte_id` | Current matte style (e.g., `shadowbox_polar`) |
| `current_thumbnail_url` | URL of the current artwork's thumbnail, served privately by the integration (changes with the picture) |
| `artwork_count` | Total number of available artworks |
| `slideshow_status` | Slideshow active status |

### Sensors: `sensor.samsung_*_personal` / `_store` / `_other`

**Auto-created in v7** — one trio per Frame TV, tracking each thumbnail
subdirectory under the per-TV folder. No manual configuration needed.

**State:** folder size in MB (icon `mdi:folder-image`)

**Attributes:** `path`, `filter`, `number_of_files`, `bytes`, `file_list`,
`file_urls`

`file_list` holds the file paths, as a core `folder` sensor does; `file_urls`
(9.6.0+) gives the URL of each file, in the same order. The bundled gallery
card's `folder_sensor` option uses both, so you can build galleries without
adding any core **Folder** sensor yourself. See the
[Frame Art Gallery guide](Frame_Art_Gallery.md).

### Camera: `camera.samsung_*_current_artwork`

**Auto-created in 9.6.0** for each Frame TV: the artwork on screen, served by
Home Assistant's camera proxy. Use it in picture cards, notifications and
HomeKit — see [Show the current artwork on a dashboard](#show-the-current-artwork-on-a-dashboard).

### Sensor: `sensor.samsung_*_ambient_light_level`

Ambient light level, read **locally** over the TV's quick-settings channel (no
SmartThings). Added in 9.18.0.

**State:** a level from about 0 (dark room) to 10 (bright room), **not lux**,
so it has no unit. Updates as soon as the TV pushes a new value. Live whenever
the TV is on, Art Mode included; unavailable only while the TV is off.

### Sensor: `sensor.samsung_*_illuminance`

Ambient light sensor (SmartThings).

**State:** Illuminance in lux

### Sensor: `sensor.samsung_*_brightness_intensity`

Art Mode brightness level.

**State:** Brightness percentage (0-100)

### Number: `number.samsung_*_art_mode_brightness`

Interactive slider for Art Mode brightness. Adjustable from the HA UI without writing automations.

**Range:** 0-100 (step 10) — converted internally to the TV's native 0-10 scale (0 stays 0, any other value is at least 1)

### Number: `number.samsung_*_art_mode_color_temperature`

Interactive slider for Art Mode color temperature.

**Range:** -5 (warmest) to +5 (coolest), step 1 — `0` is neutral

---

## Available Services

### Art Mode Control

#### `samsungtv_smart.art_get_artmode`

Get current Art Mode status.

```yaml
service: samsungtv_smart.art_get_artmode
target:
  entity_id: media_player.samsung_frame
```

#### `samsungtv_smart.art_set_artmode`

Enable or disable Art Mode.

**Parameters:**
| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `enabled` | boolean | Yes | `true` to enable, `false` to disable |

```yaml
service: samsungtv_smart.art_set_artmode
target:
  entity_id: media_player.samsung_frame
data:
  enabled: true
```

---

### Artwork Selection

#### `samsungtv_smart.art_select_image`

Display a specific artwork on Frame TV.

**Parameters:**
| Parameter | Type | Required | Default | Description |
|-----------|------|----------|---------|-------------|
| `content_id` | string | Yes | - | Artwork ID (e.g., `MY_F0001`, `SAM-S2701`) |
| `category_id` | string | No | - | Category filter |
| `show` | boolean | No | `true` | Show immediately |

```yaml
service: samsungtv_smart.art_select_image
target:
  entity_id: media_player.samsung_frame
data:
  content_id: SAM-S2701
  show: true
```

**Content ID Types:**
- Personal photos: `MY_F0001`, `MY_F0002`, etc.
- Art Store: `SAM-S2701`, `SAM-S0700`, etc.

#### `samsungtv_smart.art_available`

Get list of available artwork.

**Parameters:**
| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `category_id` | string | No | Filter by category (e.g., `MY-C0002`, `MY-C0004`) |

**Category IDs:**
- `MY-C0002` - Personal photos
- `MY-C0004` - Favorites

```yaml
service: samsungtv_smart.art_available
target:
  entity_id: media_player.samsung_frame
data:
  category_id: MY-C0004
```

#### `samsungtv_smart.art_get_current`

Get information about currently displayed artwork.

```yaml
service: samsungtv_smart.art_get_current
target:
  entity_id: media_player.samsung_frame
```

---

### Brightness Control

#### `samsungtv_smart.art_set_brightness`

Adjust Frame TV brightness.

**Parameters:**
| Parameter | Type | Required | Range | Description |
|-----------|------|----------|-------|-------------|
| `brightness` | integer | Yes | 0-100 | Brightness level |

```yaml
service: samsungtv_smart.art_set_brightness
target:
  entity_id: media_player.samsung_frame
data:
  brightness: 50
```

**Typical Values:**
- 100: Maximum (sunny rooms)
- 80: High (morning/daytime)
- 50: Medium (normal use)
- 30: Low (evening)
- 0: Minimum (night)

#### `samsungtv_smart.art_get_brightness`

Get current brightness level.

```yaml
service: samsungtv_smart.art_get_brightness
target:
  entity_id: media_player.samsung_frame
```

---

### Color Temperature Control

Adjust the warm/cool tone of artwork displayed in Art Mode. Useful for matching the room ambience (warmer in the evening, cooler during the day).

#### `samsungtv_smart.art_set_color_temperature`

Set Frame TV Art Mode color temperature.

**Parameters:**
| Parameter | Type | Required | Range | Description |
|-----------|------|----------|-------|-------------|
| `color_temperature` | integer | Yes | -5 to +5 | Color temperature value |

```yaml
service: samsungtv_smart.art_set_color_temperature
target:
  entity_id: media_player.samsung_frame
data:
  color_temperature: 0
```

**Typical Values:**
- `-5`: Warmest (most reddish/yellow tones — cozy evening look)
- `-2`: Slightly warm
- `0`: Neutral (default)
- `+2`: Slightly cool
- `+5`: Coolest (most bluish tones — bright daylight look)

#### `samsungtv_smart.art_get_color_temperature`

Get current color temperature value.

```yaml
service: samsungtv_smart.art_get_color_temperature
target:
  entity_id: media_player.samsung_frame
```

---

### Matte (Frame) Control

#### `samsungtv_smart.art_change_matte`

Change the frame style around artwork.

**Parameters:**
| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `content_id` | string | Yes | Artwork ID to apply matte to |
| `matte_id` | string | Yes | Matte style ID (format: `{type}_{color}`) |

```yaml
service: samsungtv_smart.art_change_matte
target:
  entity_id: media_player.samsung_frame
data:
  content_id: MY_F0001
  matte_id: shadowbox_polar
```

**Available Matte Types and Colors:**

> ⚠️ Available mattes and colors are **retrieved dynamically from your TV** at startup and depend on your model and firmware version. The `select.samsung_*_matte_type` and `select.samsung_*_matte_color` entities are populated automatically with the options your TV actually supports.

To see the full list supported by your TV, call:

```yaml
service: samsungtv_smart.art_get_matte_list
target:
  entity_id: media_player.samsung_frame
```

Results are logged at INFO level.

**Format:** `{type}_{color}` (e.g., `shadowbox_polar`, `modern_black`)

**Examples observed on QE55LS03D (2024):**
- Types: `none`, `modernthin`, `modern`, `modernwide`, `flexible`, `shadowbox`, `panoramic`, `triptych`, `mix`, `squares`
- Colors: `black`, `neutral`, `antique`, `warm`, `polar`, `sand`, `seafoam`, `sage`, `burgandy`, `navy`, `apricot`, `byzantine`, `lavender`, `redorange`, `skyblue`, `turquoise`

#### `samsungtv_smart.art_get_matte_list`

Get list of available matte styles for the TV.

```yaml
service: samsungtv_smart.art_get_matte_list
target:
  entity_id: media_player.samsung_frame
```

---

### Photo Filters

#### `samsungtv_smart.art_set_photo_filter`

Apply a photo filter to artwork.

**Parameters:**
| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `content_id` | string | Yes | Artwork ID |
| `filter_id` | string | Yes | Filter ID |

```yaml
service: samsungtv_smart.art_set_photo_filter
target:
  entity_id: media_player.samsung_frame
data:
  content_id: MY_F0001
  filter_id: mono
```

#### `samsungtv_smart.art_get_photo_filter_list`

Get list of available photo filters.

```yaml
service: samsungtv_smart.art_get_photo_filter_list
target:
  entity_id: media_player.samsung_frame
```

---

### Slideshow & Auto-Rotation

> **Frame generations.** Samsung uses two different APIs for this feature
> depending on firmware. Newer Frames (2024+) use `slideshow_status`; older
> Frames (≈2020–2021) only support `auto_rotation_status`. The integration
> detects which one your TV speaks on first use, persists the choice, and routes
> all reads/writes automatically. **`art_set_slideshow` and
> `art_set_auto_rotation` are therefore interchangeable aliases** — use either on
> any model.

#### `samsungtv_smart.art_set_slideshow`

Configure artwork slideshow.

**Parameters:**
| Parameter | Type | Required | Default | Description |
|-----------|------|----------|---------|-------------|
| `duration` | string | Yes | - | Rotation interval |
| `shuffle` | boolean | No | `true` | Randomize order |
| `category_id` | integer or string | No | `2` | My Collection number (2=My Photos, 4=Favourites), or the full category id of an Art Store collection |
| `sub_category_id` | string | No | - | Passed through as the Art app's `sub_category_id`. Not needed on a 2025 Frame (pass the full collection id as `category_id`) |

**Duration Options:** `3min`, `15min`, `1h`, `12h`, `1d`, `7d`, `off` — or any
integer number of minutes (e.g. `30`, `180`; `0` also stops it). Some models
reject durations outside a supported set.

The response reports what the TV says **after** the write (`status`: `value`,
`category_id`, `sub_category_id`, `type`), and an `error` when the TV did not
acknowledge the request — so a source the TV accepted but does not play shows
up instead of a bare `success: true`.

**When the TV refuses (`INVALID_PARAMETER (-7)`)**, it does not offer the
interval, or the category is empty or unknown to it. The 2025 art app accepts
`15min`, `1h`, `12h`, `1d` and `7d`, plus `3min` on Frames with more than 8 GB
of storage (`tv_flash_size` in the Frame Art sensor's `art_device_info`).
"Recently shown" (`MY-C0008`) cannot be used as a slideshow source.

**Playing an Art Store collection ("Display All" from HA).** Pass the
collection's full id as `category_id` — the `current_category_id` attribute of
the Frame Art sensor while one of its works is on screen (e.g. after starting it
once from the TV: Art Store → collection → *Display All*):

```yaml
action: samsungtv_smart.art_set_slideshow
target:
  entity_id: media_player.samsung_frame
data:
  duration: "15min"
  category_id: "STORE22_C0003_SC_477"
```

Some Frames name these categories with a plain number, such as `1921` on a 2022
Frame. Pass it as it is (since 9.20.3; not confirmed on that model yet).

Verified on a 2025 Frame (QE43LS03FAUXXH): the TV confirmed
`category_id: STORE22_C0003_SC_477`, `type: shuffleslideshow` in the read-back
and moved on to a new work from that collection one interval later. Splitting
the same id into `category_id: STORE22_C0003` + `sub_category_id:
STORE22_C0003_SC_477` was acknowledged but read back empty and never played.
`sub_category_id` is still passed through for firmwares that want it.

```yaml
service: samsungtv_smart.art_set_slideshow
target:
  entity_id: media_player.samsung_frame
data:
  duration: "15min"
  shuffle: true
  category_id: 4
```

#### `samsungtv_smart.art_set_auto_rotation`

Functionally identical to `art_set_slideshow` (alias). Provided for clarity and
backward compatibility; the integration routes it to whichever API the TV
responds to.

**Parameters:** Same as `art_set_slideshow`

```yaml
service: samsungtv_smart.art_set_auto_rotation
target:
  entity_id: media_player.samsung_frame
data:
  duration: "1h"
  shuffle: true
  category_id: 4
```

---

### Favorites Management

#### `samsungtv_smart.art_set_favourite`

Add or remove artwork from favorites.

**Parameters:**
| Parameter | Type | Required | Default | Description |
|-----------|------|----------|---------|-------------|
| `content_id` | string | Yes | - | Artwork ID |
| `status` | string | No | `on` | `on` to add, `off` to remove |

```yaml
# Add to favorites
service: samsungtv_smart.art_set_favourite
target:
  entity_id: media_player.samsung_frame
data:
  content_id: SAM-S2701
  status: "on"

# Remove from favorites
service: samsungtv_smart.art_set_favourite
target:
  entity_id: media_player.samsung_frame
data:
  content_id: SAM-S2701
  status: "off"
```

---

### Upload & Delete

#### `samsungtv_smart.art_upload`

Upload an image to the TV as artwork.

**Parameters:**
| Parameter | Type | Required | Default | Description |
|-----------|------|----------|---------|-------------|
| `file_path` | string | Yes | - | Path to image file |
| `matte_id` | string | No | `shadowbox_polar` | Default matte style |
| `file_type` | string | No | `jpg` | File type (`jpg`, `png`) |

```yaml
service: samsungtv_smart.art_upload
target:
  entity_id: media_player.samsung_frame
data:
  file_path: /config/www/my_photo.jpg
  matte_id: modern_black
```

#### `samsungtv_smart.art_delete`

Delete user-uploaded artwork (only `MY-*` content).

**Parameters:**
| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `content_id` | string | Yes | Artwork ID (must start with `MY`) |

```yaml
service: samsungtv_smart.art_delete
target:
  entity_id: media_player.samsung_frame
data:
  content_id: MY_F0015
```

---

## Thumbnail Management

### Single Thumbnail

#### `samsungtv_smart.art_get_thumbnail`

Download thumbnail for a specific artwork.

**Parameters:**
| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `content_id` | string | Yes | Artwork ID |
| `force_download` | boolean | No | Download again even if the file exists (default: false) |

```yaml
service: samsungtv_smart.art_get_thumbnail
target:
  entity_id: media_player.samsung_frame
data:
  content_id: SAM-S2701
```

### Batch Download

#### `samsungtv_smart.art_get_thumbnails_batch`

Download thumbnails for multiple artworks.

**Parameters:**
| Parameter | Type | Required | Default | Description |
|-----------|------|----------|---------|-------------|
| `category_id` | string | No | - | Filter by category |
| `favorites_only` | boolean | No | `false` | Only download favorites |
| `personal_only` | boolean | No | `false` | Only download personal photos |
| `force_download` | boolean | No | `false` | Re-download existing files |
| `cleanup_orphans` | boolean | No | `false` | **Remove local files not in artwork list** |

```yaml
# Download favorites with cleanup
service: samsungtv_smart.art_get_thumbnails_batch
target:
  entity_id: media_player.samsung_frame
data:
  favorites_only: true
  cleanup_orphans: true

# Download personal photos only
service: samsungtv_smart.art_get_thumbnails_batch
target:
  entity_id: media_player.samsung_frame
data:
  personal_only: true

# Force re-download all
service: samsungtv_smart.art_get_thumbnails_batch
target:
  entity_id: media_player.samsung_frame
data:
  force_download: true
```

### Storage Locations

Thumbnails are saved to a **per-TV** directory keyed by the config-entry ID,
which the integration creates for you:

```
/config/.storage/samsungtv_smart/frame_art/<entry_id>/
├── current.jpg          # Currently displayed artwork
├── personal/            # User-uploaded images (MY_F*)
│   ├── MY_F0001.jpg
│   └── MY_F0002.jpg
├── store/               # Samsung Art Store (SAM-S*)
│   ├── SAM-S1234567.jpg
│   └── SAM-S7654321.jpg
└── other/               # Other content types
```

> **Changed in 9.6.0.** Up to 9.5.x this was `/config/www/frame_art/<entry_id>/`.
> Home Assistant serves `www` at `/local/` **without login**, so anyone who
> reached your Home Assistant could download your own photos. Existing files are
> moved on the first start of 9.6.0. `/local/frame_art/...` URLs no longer work.
> See [RELEASE_NOTES_9.6.0.md](RELEASE_NOTES_9.6.0.md) for what to update.

**Finding your `<entry_id>`:** in **Developer Tools → Template**, enter
`{{ state_attr('sensor.<tv_name>_store', 'path') }}`. The id is the folder name
after `frame_art/`, and looks like `01KVZ1PYM5B1K2Q1YJWC22K929`. You rarely need
it: the integration publishes ready-to-use URLs.

**Access URLs.** Dashboards reach the files through the integration's endpoint,
`/api/samsungtv_smart/art/<entry_id>/<file>?token=…`. The token is random, one
per TV, and changes at each restart, so **do not type these URLs by hand**: use
the ones the integration gives you.
- The artwork on screen: `current_thumbnail_url` on `sensor.<tv_name>_frame_art`.
- Each thumbnail: `file_urls` on `sensor.<tv_name>_personal`, `_store`,
  `_other`, in the same order as `file_list`.
- One artwork: `thumbnail_url` in the response of `art_get_thumbnail`.

A request that is logged in to Home Assistant needs no token.

### Show the current artwork on a dashboard

Use the integration's camera, `camera.<tv_name>_current_artwork`. It is created
for every Frame, and it refreshes on its own when the artwork changes. A plain
Picture card on a fixed URL would look stuck.

```yaml
type: picture-entity
entity: camera.<tv_name>_current_artwork
camera_view: auto
show_name: false
show_state: false
```

or, with buttons over it:

```yaml
type: picture-glance
title: Currently displayed
camera_image: camera.<tv_name>_current_artwork
camera_view: auto
fit_mode: cover
entities: []
```

The camera works in notifications too
(`image: /api/camera_proxy/camera.<tv_name>_current_artwork`) and in HomeKit.

> **A Local File or Generic Camera you made before 9.6.0** points at the old
> `www` file and shows nothing now. **Settings → Repairs** names it. Switch to
> `camera.<tv_name>_current_artwork`, or, for a Local File camera, change its
> file path to
> `/config/.storage/samsungtv_smart/frame_art/<entry_id>/current.jpg`.

### Folder Sensors

The integration registers `sensor.<tv_name>_personal`, `…_store` and `…_other`
for each Frame, so you do not need to add any Folder sensor yourself:
point the gallery card's `folder_sensor` at one of those.

> **Before 9.6.0** some setups added core **Folder** sensors (`platform: folder`
> in YAML then, a Folder entry under Settings → Devices & services now) on
> `/config/www/frame_art/<entry_id>/...`. That folder is gone. Remove them and use the integration's sensors, which have the same
> attributes plus `file_urls`.
>
> A **Folder Watcher** (set up in the UI) on that folder cannot be pointed
> elsewhere: delete it, and add it again under
> `/config/.storage/samsungtv_smart/frame_art/` only if an automation needs it
> (that path must be in `allowlist_external_dirs`). **Settings → Repairs** names
> such watchers since 9.6.2.

---

## Configuration Examples

### Input Helpers

```yaml
# configuration.yaml
input_number:
  frame_brightness:
    name: Frame TV Brightness
    min: 0
    max: 100
    step: 10
    initial: 50

input_select:
  frame_matte_type:
    name: Frame Matte Type
    # These options are examples — actual options depend on your TV model/firmware.
    # Check select.samsung_*_matte_type for the real list populated from your TV.
    options:
      - none
      - modernthin
      - modern
      - modernwide
      - flexible
      - shadowbox
      - panoramic
      - triptych
      - mix
      - squares
    initial: shadowbox

  frame_matte_color:
    name: Frame Matte Color
    # These options are examples — actual options depend on your TV model/firmware.
    # Check select.samsung_*_matte_color for the real list populated from your TV.
    options:
      - black
      - neutral
      - antique
      - warm
      - polar
      - sand
      - seafoam
      - sage
      - burgandy
      - navy
      - apricot
      - byzantine
      - lavender
      - redorange
      - skyblue
      - turquoise
    initial: polar

  frame_slideshow_duration:
    name: Slideshow Duration
    options:
      - 3min
      - 15min
      - 1h
      - 12h
      - 1d
      - 7d
    initial: 15min

  frame_category:
    name: Frame Category
    options:
      - Personal
      - Favorites
    initial: Favorites
```

---

## Automation Examples

More complete recipes (presence, music, day and night brightness, slideshow,
AI matte, two Frames) are in the
[automations cookbook](Frame_Art_Automations.md#how-do-i).

### Sync Favorites Thumbnails

```yaml
alias: "Frame Art: Sync Favorites"
triggers:
  - trigger: time_pattern
    hours: "/6"
actions:
  - action: samsungtv_smart.art_get_thumbnails_batch
    target:
      entity_id: media_player.samsung_frame
    data:
      favorites_only: true
      cleanup_orphans: true
  - delay:
      seconds: 2
  - action: homeassistant.update_entity
    target:
      entity_id: sensor.samsung_frame_store
mode: single
```

### Weekend Slideshow

```yaml
alias: "Frame Art: Weekend Slideshow"
triggers:
  - trigger: time
    at: "09:00:00"
conditions:
  - condition: time
    weekday:
      - sat
      - sun
actions:
  - action: samsungtv_smart.art_set_slideshow
    target:
      entity_id: media_player.samsung_frame
    data:
      duration: "15min"
      shuffle: true
      category_id: 4
mode: single
```

### Sync Matte from TV

Only for a dashboard built on your own `input_select` helpers.
`select.samsung_*_matte_type` and `select.samsung_*_matte_color` already follow
the TV, and choosing an option there applies it: no helper, no automation.

```yaml
alias: "Frame Art: Sync Matte from TV"
triggers:
  - trigger: state
    entity_id: sensor.samsung_frame_frame_art
    attribute: current_matte_id
actions:
  - variables:
      matte_id: >-
        {{ state_attr('sensor.samsung_frame_frame_art', 'current_matte_id') |
        default('none', true) | lower }}
      matte_type: |
        {% if matte_id in ['none', '', None] or '_' not in matte_id %}
          none
        {% else %}
          {{ matte_id.split('_')[0] | lower }}
        {% endif %}
      matte_color: |
        {% if matte_id in ['none', '', None] or '_' not in matte_id %}
          {{ states('input_select.frame_matte_color') }}
        {% else %}
          {{ matte_id.split('_')[1] | lower }}
        {% endif %}
  - action: input_select.select_option
    target:
      entity_id: input_select.frame_matte_type
    data:
      option: "{{ matte_type | trim }}"
  - action: input_select.select_option
    target:
      entity_id: input_select.frame_matte_color
    data:
      option: "{{ matte_color | trim }}"
mode: queued
max: 5
```

### Adaptive Brightness

```yaml
alias: "Frame Art: Adaptive Brightness"
triggers:
  - trigger: time_pattern
    minutes: "/15"
conditions:
  - condition: state
    entity_id: switch.samsung_frame_frame_art_mode
    state: "on"
actions:
  - action: samsungtv_smart.art_set_brightness
    target:
      entity_id: media_player.samsung_frame
    data:
      brightness: >
        {% if state_attr('sun.sun', 'elevation') > 30 %}
          80
        {% elif state_attr('sun.sun', 'elevation') > 0 %}
          50
        {% else %}
          20
        {% endif %}
mode: single
```

### Night Mode

```yaml
alias: "Frame Art: Night Mode"
triggers:
  - trigger: time
    at: "22:00:00"
conditions:
  - condition: state
    entity_id: media_player.samsung_frame
    state: "on"
actions:
  - action: switch.turn_on
    target:
      entity_id: switch.samsung_frame_frame_art_mode
  - action: samsungtv_smart.art_set_brightness
    target:
      entity_id: media_player.samsung_frame
    data:
      brightness: 20
mode: single
```

---

## Troubleshooting

### Art Mode Commands Fail

**Symptoms:** "Failed to turn Art Mode ON" warning

**Solutions:**
1. Enable debug logging:
   ```yaml
   logger:
     logs:
       custom_components.samsungtv_smart: debug
       custom_components.samsungtv_smart.api.art: debug
   ```

2. Check for WebSocket reconnection messages in logs
3. The switch now has automatic retry (3 attempts)
4. Restart Home Assistant if issues persist

### Thumbnails Not Downloading

**Symptoms:** Batch download fails or returns 0 bytes

**Solutions:**
1. Verify TV is on and in Art Mode
2. Check network connection
3. Some Art Store content may be DRM-protected
4. Try single thumbnail first:
   ```yaml
   service: samsungtv_smart.art_get_thumbnail
   target:
     entity_id: media_player.samsung_frame
   data:
     content_id: MY_F0001
   ```

### Gallery Not Updating After Removing Favorites

**Issue:** Deleted favorites still appear in gallery

**Solution:** Use `cleanup_orphans` and refresh folder sensor:
```yaml
- action: samsungtv_smart.art_get_thumbnails_batch
  target:
    entity_id: media_player.samsung_frame
  data:
    favorites_only: true
    cleanup_orphans: true
- delay:
    seconds: 2
- action: homeassistant.update_entity
  target:
    entity_id: sensor.store
```

### Matte Case Sensitivity

**Error:** `Invalid option: SHADOWBOX (possible options: shadowbox, ...)`

**Cause:** TV returns uppercase matte IDs

**Solution:** Use `| lower` in templates:
```yaml
matte_id: >-
  {{ state_attr('sensor.samsung_frame_frame_art', 'current_matte_id') | lower }}
```

### OAuth Token Issues

See main [README.md](README.md) for OAuth2 setup and troubleshooting.

---

## See Also

- **[Frame Art Gallery Guide](Frame_Art_Gallery.md)** - Interactive Lovelace galleries
- **[Main README](README.md)** - Integration overview and OAuth2 setup

---

Enjoy your Frame Art! 🎨✨
