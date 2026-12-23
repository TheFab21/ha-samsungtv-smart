# 🤖 Frame Art Automations - Cookbook

Ready-to-adapt automations, scripts and helpers built on top of this
integration, plus the platform pitfalls each one runs into.

Every recipe uses placeholders you must replace:

| Placeholder | Where to find it |
|---|---|
| `<tv>` | the slug of your Frame's entities, e.g. `samsung_hacs` in `switch.samsung_hacs_art_mode` |
| `<ENTRY_ID>` | `{{ state_attr('sensor.<tv>_store', 'path') }}` in **Developer tools → Template** → `/config/.storage/samsungtv_smart/frame_art/<ENTRY_ID>/store/` |
| `<media_player>` | your Frame's `media_player` entity |

> **Entity ids are not guessable.** Several entities are named from a
> *translated* name, and Home Assistant freezes an entity id at creation time.
> A Frame set up before the integration translated `switch.art_mode` keeps
> `switch.<tv>_art_mode`; one set up after gets `switch.<tv>_mode_art` in
> French. Entities whose name is hardcoded in the integration
> (`_art_mode_brightness`, `_art_mode_color_temperature`, `_brightness_sensor`,
> `_art_metadata`) are always English. List yours before copying anything:
>
> ```jinja
> {{ device_entities(device_id('<media_player>')) | join('\n') }}
> ```

---

## How do I…?

| I want to… | Recipe |
|---|---|
| show art when someone is home, and turn the Frame off when the house is empty | [Art Mode when someone is home](#art-mode-when-someone-is-home) |
| show art while the amplifier plays music | [Art Mode while music plays](#art-mode-while-music-plays) |
| dim the art in the evening, with no extra sensor | [Brightness by day and by night](#brightness-by-day-and-by-night) |
| match the brightness to the room | [Ambient light sensor drives Art Mode brightness](#ambient-light-sensor-drives-art-mode-brightness) |
| run a slideshow at any interval, from any source | [Slideshow with a selectable source](#slideshow-with-a-selectable-source) |
| draw one artwork at random from a button, also from my own selection | [Random artwork from favourites and personal photos](#random-artwork-from-favourites-and-personal-photos) |
| pick my own list of artworks by long-pressing them | [A curated selection](#a-curated-selection) |
| let an AI choose the matte | [AI-chosen matte after every artwork change](#ai-chosen-matte-after-every-artwork-change) |
| see new favourites and photos in the gallery | [Keep the gallery up to date](#keep-the-gallery-up-to-date) |
| do all this with two Frames | [Two Frames](#two-frames) |
| get a complete dashboard page | [lovelace-sections.yaml](examples/frame_art/lovelace-sections.yaml) |
| upload my own collection, sorted in folders | [Art library](Frame_Art_Gallery.md#art-library-upload-your-own-collection) |

---

## Table of Contents

- [Art Mode when someone is home](#art-mode-when-someone-is-home)
- [Art Mode while music plays](#art-mode-while-music-plays)
- [Brightness by day and by night](#brightness-by-day-and-by-night)
- [Ambient light sensor drives Art Mode brightness](#ambient-light-sensor-drives-art-mode-brightness)
- [Slideshow with a selectable source](#slideshow-with-a-selectable-source)
- [Random artwork from favourites and personal photos](#random-artwork-from-favourites-and-personal-photos)
- [AI-chosen matte after every artwork change](#ai-chosen-matte-after-every-artwork-change)
- [A curated selection](#a-curated-selection)
- [Keep the gallery up to date](#keep-the-gallery-up-to-date)
- [Two Frames](#two-frames)
- [Platform pitfalls](#platform-pitfalls)

---

## Art Mode when someone is home

Shows art during the hours you choose while somebody is home, and turns the
Frame off when the house is empty.

```yaml
automation:
  - alias: 'Frame Art: Art Mode when someone is home'
    mode: single
    triggers:
      - trigger: time_pattern
        minutes: /20
      - trigger: state
        entity_id: [person.alice, person.bob]
        to: home
    conditions:
      - condition: or
        conditions:
          - {condition: state, entity_id: person.alice, state: home}
          - {condition: state, entity_id: person.bob, state: home}
      # Both: with the "Report media player off in Art Mode" option on, the
      # media player is also `off` while art is on screen.
      - condition: state
        entity_id: <media_player>
        state: 'off'
      - condition: state
        entity_id: switch.<tv>_art_mode
        state: 'off'
      - condition: or
        conditions:
          - condition: time
            after: '07:00:00'
            before: '20:00:00'
            weekday: [mon, tue, wed, thu, fri]
          - condition: time
            after: '10:00:00'
            before: '20:00:00'
            weekday: [sat, sun]
    actions:
      - variables:
          artwork: >-
            {{ state_attr('sensor.<tv>_frame_art', 'current_content_id')
               | default('', true) }}
      - choose:
          # Show the last artwork again: this also turns the TV on and
          # switches it to Art Mode.
          - conditions:
              - condition: template
                value_template: "{{ artwork not in ['', 'unknown', 'unavailable'] }}"
            sequence:
              - action: samsungtv_smart.art_select_image
                target:
                  entity_id: <media_player>
                data:
                  content_id: '{{ artwork }}'
                  show: true
        # No artwork known yet, e.g. Home Assistant restarted with the TV off.
        default:
          - action: switch.turn_on
            target:
              entity_id: switch.<tv>_art_mode

  - alias: 'Frame Art: off when nobody is home'
    mode: single
    triggers:
      - trigger: state
        entity_id: [person.alice, person.bob]
      - trigger: time_pattern
        minutes: /20
    conditions:
      # `unknown` is not "away": right after a restart it must not turn
      # the TV off.
      - condition: template
        value_template: >-
          {{ states('person.alice') not in ['home', 'unknown', 'unavailable']
             and states('person.bob') not in ['home', 'unknown', 'unavailable'] }}
      # Only while art is on screen: never cuts a programme.
      - condition: state
        entity_id: switch.<tv>_art_mode
        state: 'on'
    actions:
      - action: switch.turn_off
        target:
          entity_id: switch.<tv>_power
```

- **Turning the TV off by hand does not last**: the next pass turns it back on.
  To be able to say no, add a toggle helper and a condition on it.
- Use `switch.<tv>_power` to turn the panel off. Turning
  `switch.<tv>_art_mode` off goes back to the TV picture.
- A lamp or a plug can keep the same hours: copy the automation, replace the
  actions with `switch.turn_on`, and the two TV conditions with one on the plug.

---

## Art Mode while music plays

When the amplifier plays music and nothing is on the TV, show art.

```yaml
automation:
  - alias: 'Frame Art: Art Mode while music plays'
    mode: single
    max_exceeded: silent
    triggers:
      - trigger: state
        entity_id: media_player.<amplifier>
        attribute: media_title
        for: '00:01:00'        # a track that stays, not a skipped one
    conditions:
      - condition: state
        entity_id: media_player.<amplifier>
        attribute: media_content_type
        state: music
      - condition: state
        entity_id: switch.<tv>_art_mode
        state: 'off'
        for: '00:00:10'
      # Leave a programme alone: remove this one to switch to art anyway.
      - condition: state
        entity_id: <media_player>
        state: 'off'
      # At most once every 5 minutes, whatever the playlist does.
      - condition: template
        value_template: >-
          {% set last = this.attributes.last_triggered %}
          {{ last is none or as_timestamp(now()) - as_timestamp(last) > 300 }}
    actions:
      - variables:
          artwork: >-
            {{ state_attr('sensor.<tv>_frame_art', 'current_content_id')
               | default('', true) }}
      - choose:
          - conditions:
              - condition: template
                value_template: "{{ artwork not in ['', 'unknown', 'unavailable'] }}"
            sequence:
              - action: samsungtv_smart.art_select_image
                target:
                  entity_id: <media_player>
                data:
                  content_id: '{{ artwork }}'
                  show: true
        default:
          - action: switch.turn_on
            target:
              entity_id: switch.<tv>_art_mode
```

`media_title` rather than the `playing` state: a web radio stays `playing` all
day, while its title changes with each track. If your amplifier reports no
title or content type, check its attributes in Developer tools → States and
trigger on what it does publish.

---

## Brightness by day and by night

Two levels, one for the day and one for the evening, with no light sensor.

```yaml
automation:
  - alias: 'Frame Art: day and night brightness'
    mode: single
    triggers:
      # Each time art comes on: some Frames start Art Mode at another
      # brightness. The 10 seconds let the TV finish.
      - trigger: state
        entity_id: switch.<tv>_art_mode
        from: 'off'
        to: 'on'
        for: '00:00:10'
      - trigger: sun
        event: sunrise
        offset: '01:00:00'
      - trigger: sun
        event: sunset
        offset: '-00:30:00'
    conditions:
      - condition: state
        entity_id: switch.<tv>_art_mode
        state: 'on'
    actions:
      - choose:
          - conditions:
              - condition: sun
                after: sunrise
                after_offset: '01:00:00'
                before: sunset
                before_offset: '-00:30:00'
            sequence:
              - action: number.set_value
                target:
                  entity_id: number.<tv>_art_mode_brightness
                data:
                  value: 20
        default:
          - action: number.set_value
            target:
              entity_id: number.<tv>_art_mode_brightness
            data:
              value: 10
```

Set `select.<tv>_brightness_sensor` to `off` first, or the TV's own sensor
overwrites these values. Use multiples of 10: the TV has 10 real steps. Do not
run this together with the lux recipe below, they would fight.

---

## Ambient light sensor drives Art Mode brightness

The Frame's built-in sensor reads the light falling *on the panel*, not the
light in the room. On a wall facing a window it under-reads at the worst
moment. An external lux sensor does better — but **the TV's own sensor must be
turned off first**, or it keeps overwriting whatever you write.

```yaml
automation:
  - alias: Frame art brightness follows the room
    triggers:
      - trigger: state
        entity_id: sensor.living_room_illuminance
        for: "00:02:00"          # don't chase every passing cloud
      - trigger: state
        entity_id: switch.<tv>_art_mode
        to: "on"                 # re-apply when art comes back on
    conditions:
      - condition: state
        entity_id: switch.<tv>_art_mode
        state: "on"
    actions:
      - variables:
          lux: "{{ states('sensor.living_room_illuminance') | float(0) }}"
          target: >-
            {% if   lux <  10 %}10
            {% elif lux <  40 %}20
            {% elif lux < 100 %}40
            {% elif lux < 250 %}60
            {% elif lux < 600 %}80
            {% else %}100{% endif %}
      - condition: template          # skip no-op writes
        value_template: >-
          {{ target | int != states('number.<tv>_art_mode_brightness') | int(-1) }}
      - action: number.set_value
        target:
          entity_id: number.<tv>_art_mode_brightness
        data:
          value: "{{ target | int }}"
    mode: restart
```

**Set `select.<tv>_brightness_sensor` to `off`** before enabling this, and keep
`button.<tv>_art_mode_brightness_reset` in mind as the way back to the TV's own
behaviour.

Notes:

- The slider is 0–100 but the TV has only 10 real steps, so stick to multiples
  of 10 — anything else just rounds.
- `number.<tv>_art_mode_brightness` is deliberately `unavailable` whenever art
  is not on screen: outside Art Mode the TV returns bogus values (a standby
  read of `brightness=10` shows up as a phantom 100%). Hence the
  re-apply trigger on art mode turning on.
- `number.<tv>_art_mode_color_temperature` (−5 warm → +5 cool) does more for
  "looks like a real print" after sunset than brightness alone.

The TV's own reading is available too, to compare against the external one:

- **`sensor.<tv>_ambient_light_level`**, read locally (no SmartThings), live
  in Art Mode too. It is a level from about 0 (dark room) to 10 (bright room),
  not lux.
- `sensor.*_illuminance`, in lux, if SmartThings is configured and your Frame
  publishes its *Light Sensor* child device.

Both come from the same sensor on the panel, so they share its placement
problem.

---

## Slideshow with a selectable source

A slideshow that picks a random artwork from the **favourites** folder
(`SAM-*`), the **personal** folder (`MY_*`), both, or a curated selection.

Home Assistant runs it, not the TV, so the interval can be anything: the TV's
own slideshow accepts only its presets on recent models (3 min, 15 min, 1 h,
12 h, 1 day, 7 days). Turn the TV's slideshow off while this one runs.

### Helpers

| Type | Name | Options |
|---|---|---|
| Toggle | Slideshow | — |
| Dropdown | Slideshow interval | `5` `10` `15` `30` `60` `120` `240` |
| Dropdown | Slideshow source | `Favourites` `Personal` `Both` `Selection` |

### Automation

```yaml
automation:
  - alias: 'Frame Art: slideshow'
    mode: restart
    triggers:
      - trigger: state
        entity_id: input_boolean.slideshow
        to: 'on'
      - trigger: state
        # Apply a change of source or interval at once, instead of after the
        # current delay.
        entity_id:
          - input_select.slideshow_source
          - input_select.slideshow_interval
    conditions:
      - condition: state
        entity_id: input_boolean.slideshow
        state: 'on'
    actions:
      - if:
          - condition: state
            entity_id: switch.<tv>_power
            state: 'off'
        then:
          - action: switch.turn_on
            target:
              entity_id: switch.<tv>_power
      - repeat:
          while:
            - condition: state
              entity_id: input_boolean.slideshow
              state: 'on'
          sequence:
            - variables:
                content_ids: >
                  {% set src = states('input_select.slideshow_source') %}
                  {% set ns = namespace(files=[], ids=[]) %}
                  {% if src == 'Selection' %}
                    {# content ids already: see "A curated selection" #}
                    {% set ns.ids = state_attr('sensor.frame_selection_<tv>', 'content_ids')
                       | default([], true) | list %}
                  {% endif %}
                  {% if src in ['Favourites', 'Both'] %}
                    {% set ns.files = ns.files
                       + (state_attr('sensor.<tv>_store', 'file_list') | default([], true)) %}
                  {% endif %}
                  {% if src in ['Personal', 'Both'] %}
                    {% set ns.files = ns.files
                       + (state_attr('sensor.<tv>_personal', 'file_list') | default([], true)) %}
                  {% endif %}
                  {% for file in ns.files %}
                    {% set filename = file.split('/')[-1] if '/' in file else file %}
                    {% set content_id = filename.replace('.jpg', '').replace('.JPG', '').replace('.jpeg', '').replace('.JPEG', '').strip() %}
                    {% if content_id.startswith('SAM-') or content_id.startswith('MY') %}
                      {% set ns.ids = ns.ids + [content_id] %}
                    {% endif %}
                  {% endfor %}
                  {{ ns.ids }}
            - condition: template
              value_template: '{{ content_ids | length > 0 }}'
            - action: samsungtv_smart.art_select_image
              target:
                entity_id: <media_player>
              data:
                content_id: '{{ content_ids | random }}'
                show: true
                # Only the first pick may wake the TV (8.14.1+); later ones
                # are skipped unless Art Mode is already on screen.
                wake: '{{ repeat.first }}'
              response_variable: result
            # Optional: write in the logbook what was shown, or skipped.
            - action: logbook.log
              data:
                name: Frame Art slideshow
                message: >-
                  {% set r = result['<media_player>'] | default({}) %}
                  {{ 'skipped, Art Mode is off' if r.skipped | default(false)
                     else r.error | default(r.content_id | default('?')) }}
            - delay:
                minutes: "{{ states('input_select.slideshow_interval') | int(60) }}"
```

Why it is built this way:

- `wake: '{{ repeat.first }}'` keeps the loop from waking the TV. The loop runs
  as long as the toggle is on, also once the TV has been turned off for the
  night, and `art_select_image` powers the TV on and switches it to Art Mode
  by default: one pick per interval used to wake a sleeping Frame every hour,
  and to pull a TV out of the programme being watched. The first pick, right
  after the slideshow is switched on, still wakes it. Needs 8.14.1 — on older
  versions the unknown `wake` key is rejected; wrap the call in an `if` on
  `state_attr('<media_player>', 'art_mode_status') == 'on'` instead.
- A `{% set %}` inside `{% if %}` does not survive the block in Jinja, hence
  the `namespace`.
- The folder sensors publish **absolute paths**, and the file name *is* the
  `content_id` — the integration writes `<content_id>.jpg`.
- Do **not** try to turn `_` back into `:` in those names. The integration
  encodes `:` as `_` when writing the file, so a `_` in a file name is
  undecidable. It does not matter for `SAM-*`, which contain neither.
- `mode: restart` is what makes a **Next** button work: calling
  `automation.trigger` with `skip_condition: true` restarts the sequence, which
  interrupts the `delay` and picks a new artwork immediately.
- The source and interval triggers need the `conditions` block, otherwise
  changing them while the slideshow is off would wake the TV.

To **end the slideshow when art leaves the screen** instead of letting it wait
for the next Art Mode, add:

```yaml
automation:
  - alias: 'Frame Art: stop the slideshow with Art Mode'
    triggers:
      - trigger: state
        entity_id: switch.<tv>_art_mode
        from: 'on'
        to: 'off'
    actions:
      - action: input_boolean.turn_off
        target:
          entity_id: input_boolean.slideshow
```

A **Next** button, for a dashboard:

```yaml
tap_action:
  action: perform-action
  perform_action: automation.trigger
  target:
    entity_id: automation.frame_art_slideshow
  data:
    skip_condition: true
```

> If the selected folder is empty the `condition` stops the run while the toggle
> stays `on`. Add a fallback branch if that bothers you.

---

## Random artwork from favourites and personal photos

A dashboard button cannot evaluate Jinja — a `tap_action` only passes fixed
values. The draw therefore has to live in a script.

By default it draws from the favourites and the personal photos. Give it the
slideshow's source dropdown and it draws from whatever is chosen there,
[your own selection](#a-curated-selection) included.

```yaml
script:
  frame_art_random_artwork:
    alias: 'Frame Art: random artwork (favourites + personal)'
    icon: mdi:shuffle-variant
    mode: restart
    fields:
      tv_entity:
        name: Frame TV
        required: true
        selector:
          entity:
            domain: media_player
      store_sensor:
        name: Favourites folder sensor
        required: true
        selector:
          entity:
            domain: sensor
      personal_sensor:
        name: Personal folder sensor
        required: true
        selector:
          entity:
            domain: sensor
      source_select:
        name: Source dropdown (optional)
        description: Favourites, Personal, Both or Selection. Both without it.
        required: false
        selector:
          entity:
            domain: input_select
      selection_sensor:
        name: Selection sensor (only for the Selection source)
        required: false
        selector:
          entity:
            domain: sensor
    sequence:
      - variables:
          content_ids: >
            {% set chosen = states(source_select) if source_select | default('') else '' %}
            {% set src = chosen if chosen in ['Favourites', 'Personal', 'Selection'] else 'Both' %}
            {% set ns = namespace(ids=[], files=[]) %}
            {% if src == 'Selection' and selection_sensor | default('') %}
              {% set ns.ids = state_attr(selection_sensor, 'content_ids')
                 | default([], true) | list %}
            {% endif %}
            {% if src in ['Favourites', 'Both'] %}
              {% set ns.files = ns.files
                 + (state_attr(store_sensor, 'file_list') | default([], true)) %}
            {% endif %}
            {% if src in ['Personal', 'Both'] %}
              {% set ns.files = ns.files
                 + (state_attr(personal_sensor, 'file_list') | default([], true)) %}
            {% endif %}
            {% for file in ns.files %}
              {% set filename = file.split('/')[-1] if '/' in file else file %}
              {% set content_id = filename.replace('.jpg', '').replace('.JPG', '').replace('.jpeg', '').replace('.JPEG', '').strip() %}
              {% if content_id.startswith('SAM-') or content_id.startswith('MY') %}
                {% set ns.ids = ns.ids + [content_id] %}
              {% endif %}
            {% endfor %}
            {{ ns.ids }}
      - condition: template
        value_template: '{{ content_ids | length > 0 }}'
      - action: samsungtv_smart.art_select_image
        target:
          entity_id: '{{ tv_entity }}'
        data:
          content_id: '{{ content_ids | random }}'
          show: true
```

Call it from a tile. Note `data.variables`, not `data`:

```yaml
- type: tile
  entity: <media_player>
  name: Random artwork
  icon: mdi:shuffle-variant
  hide_state: true
  tap_action: &random
    action: perform-action
    perform_action: script.turn_on
    target:
      entity_id: script.frame_art_random_artwork
    data:
      variables:
        tv_entity: <media_player>
        store_sensor: sensor.<tv>_store
        personal_sensor: sensor.<tv>_personal
        # Optional: follow the source chosen for the slideshow.
        source_select: input_select.slideshow_source
        selection_sensor: sensor.frame_selection_<tv>
  icon_tap_action: *random
```

With an empty folder or selection the script stops at its condition, and the
artwork on screen stays.

---

## AI-chosen matte after every artwork change

Whenever the displayed artwork changes — slideshow, gallery, remote, Samsung
app — check whether it has a matte, and if not, let a vision model pick one
from the TV's catalogue.

This uses the [LLM Vision](https://github.com/valentinfrlch/ha-llmvision)
custom integration, because its action takes a camera (or a file path),
while `ai_task` / `openai_conversation` expect a media-source attachment and
the thumbnail is not a media source.

Give LLM Vision the integration's **`camera.<tv>_current_artwork`** entity.
Do not pass a path to `current.jpg`: since 9.6.0 that file lives in the
integration's private folder (`/config/.storage/samsungtv_smart/...`), and a
script still pointing at the old `/config/www/frame_art/...` path fails with
"File ... does not exist".

The script reads the colours from the TV itself (the options of
`select.<tv>_matte_color`) and gives the model each colour's exact value on the
panel, so it matches the artwork against real colours rather than names. It
keeps to the two types that fit any artwork: `flexible` and `shadowbox`. The
others (`modern*`, `panoramic`, `triptych`, `mix`, `squares`) only compose
when the image matches the panel's size or ratio exactly, and the TV quietly
ignores them otherwise.

```yaml
script:
  frame_art_auto_matte:
    alias: 'Frame Art: AI matte'
    mode: single
    max_exceeded: silent
    fields:
      tv_entity: {name: Frame TV, required: true, selector: {entity: {domain: media_player}}}
      art_sensor: {name: Frame Art sensor, required: true, selector: {entity: {domain: sensor}}}
      camera: {name: Current artwork camera, required: true, selector: {entity: {domain: camera}}}
      provider: {name: LLM Vision provider id, required: true, selector: {text: }}
      model: {name: Model, required: true, selector: {text: }}
      force: {name: Force, required: false, default: false, selector: {boolean: }}
    sequence:
      - variables:
          content_id: "{{ state_attr(art_sensor, 'current_content_id') }}"
          matte_now: "{{ (state_attr(art_sensor, 'current_matte_id') or 'none') | lower }}"
          # Exact panel colours of the Frame mattes (from the TV's art app).
          palette:
            black: '#222221'
            neutral: '#898886'
            antique: '#E0DBD2'
            warm: '#E7E7DF'
            polar: '#E8E6E7'
            sand: '#A49171'
            seafoam: '#5A6865'
            sage: '#AAB08D'
            burgandy: '#62272E'
            navy: '#27354A'
            apricot: '#EFBC60'
            byzantine: '#885689'
            lavender: '#B6ABB1'
            redorange: '#DB6742'
            skyblue: '#69C0D3'
            turquoise: '#2E968D'
          # The colours this TV offers, as its matte colour select lists them.
          color_select: >-
            {{ art_sensor | replace('sensor.', 'select.')
               | replace('_frame_art', '_matte_color') }}
          colors: >-
            {% set ok = (state_attr(color_select, 'options') or [])
                        | select('in', palette) | list %}
            {{ ok if ok else palette | list }}
          color_lines: |-
            {% for c in colors %}- {{ c }} ({{ palette[c] }})
            {% endfor %}

      # The TV reports "none", "none_none" or nothing at all when there is no
      # matte, and may upper-case the id (SHADOWBOX_POLAR).
      - condition: template
        value_template: >-
          {{ content_id not in [none, '', 'unknown', 'unavailable']
             and (force | default(false) or matte_now.startswith('none')) }}

      - action: llmvision.image_analyzer
        data:
          provider: '{{ provider }}'
          model: '{{ model }}'
          image_entity: ['{{ camera }}']
          include_filename: false
          target_width: 640
          # The answer is 3 tokens, but a reasoning model counts its thinking
          # against this ceiling: too low and it is cut off before answering.
          max_tokens: 100
          temperature: 0.2
          message: >-
            Pick a matte for this artwork on a Samsung The Frame TV.
            Answer ONLY with a type_colour identifier, lower case, no prose.

            Types: shadowbox (deep frame, for modern images), flexible (flat
            mat, for classical paintings).

            Colours (identifier and the matte's exact colour on the panel):

            {{ color_lines }}

            Compare the artwork's colours with these values. The colour must
            complement the artwork without competing with it: a neutral or
            muted tone for a very colourful work, a tone taken from the image
            for a sober one. polar, warm and antique are three almost
            identical whites: pick one only when the work really calls for
            white.
            Example of a valid answer: flexible_sage
        response_variable: ai

      - variables:
          types: [flexible, shadowbox]
          # Never trust the raw answer: extract the first word_word pattern and
          # validate both halves against the lists.
          guess: >-
            {{ ((ai.response_text | default('')) | lower
                | regex_findall('[a-z]+_[a-z]+') | first | default('')) }}
          matte_id: >-
            {% set p = guess.split('_') %}
            {% if p | length == 2 and p[0] in types and p[1] in colors %}
              {{ guess }}
            {% else %}
              flexible_neutral
            {% endif %}

      - action: samsungtv_smart.art_change_matte
        target:
          entity_id: '{{ tv_entity }}'
        data:
          content_id: '{{ content_id }}'
          matte_id: '{{ matte_id }}'
        # The service returns {"success": true} or {"error": "..."} instead of
        # raising, so without this a refusal looks like a success in the trace.
        response_variable: matte_result

      - alias: Redisplay the artwork, or the old matte stays on screen
        if:
          - condition: template
            value_template: "{{ is_state(art_sensor, 'on') }}"
        then:
          - delay: {seconds: 1}
          - action: samsungtv_smart.art_select_image
            target:
              entity_id: '{{ tv_entity }}'
            data:
              content_id: '{{ content_id }}'
              show: true

      - action: logbook.log
        data:
          name: Frame Art auto matte
          message: >-
            {{ content_id }}: {{ matte_id }}
            {{ '(AI)' if matte_id == guess
               else '(fallback, unusable answer: ' ~ (ai.response_text | default('empty')) ~ ')' }}
            — TV said {{ matte_result }}
```

Trigger it per TV:

```yaml
automation:
  - alias: 'Frame Art: AI matte'
    mode: single
    max_exceeded: silent
    triggers:
      # Doubles as a debounce and as a settle delay: the integration needs a
      # moment to fetch the new artwork's thumbnail.
      - trigger: state
        entity_id: sensor.<tv>_frame_art
        attribute: current_content_id
        for: '00:00:10'
    conditions:
      - condition: state
        entity_id: switch.<tv>_art_mode
        state: 'on'
    actions:
      - action: script.turn_on
        target:
          entity_id: script.frame_art_auto_matte
        data:
          variables:
            tv_entity: <media_player>
            art_sensor: sensor.<tv>_frame_art
            camera: camera.<tv>_current_artwork
            provider: <LLM_VISION_PROVIDER_ID>
            model: gpt-4o-mini
```

**The redisplay step is not optional.** `change_matte` stores the matte but the
panel keeps showing the old frame until the artwork is re-selected. The
integration's own matte selects do this internally; the bare service does not.
The `is_state(art_sensor, 'on')` guard matters too: `show: true` can wake the
panel into Art Mode when nothing is being displayed.

Test the script by hand with `force: true` before enabling the automation —
that bypasses the "already has a matte" check, so it works on whatever is
currently on screen.

If the TV reports `success` and nothing changes, the `type_colour` pair does
not exist on your model: the TV validates and silently ignores it. List what it
really accepts with `samsungtv_smart.art_get_matte_list` and narrow the prompt
to that.

---

## A curated selection

A hand-picked list of artworks, shown in its own gallery and usable as a
slideshow source. Long-press an artwork in the main gallery to add it,
long-press it in the selection gallery to remove it.

> **Changed in 9.6.0.** This recipe used to build a folder of symlinks under
> `/config/www/frame_art/` and read it with a core `folder` sensor. The
> pictures are no longer in `www`, which Home Assistant served without login
> (see [RELEASE_NOTES_9.6.0.md](RELEASE_NOTES_9.6.0.md)). That folder is moved
> on the first start of 9.6.0 and its links then point nowhere. Remove the old
> `shell_command`, `folder` sensor and `allowlist_external_dirs` entries, and
> use the version below. Nothing on disk, no shell, no allowlist. A slideshow
> whose **Selection** source still reads that folder sensor's `file_list` keeps
> showing only what was left in the folder: point it at the new sensor's
> `content_ids`, as in [Slideshow with a selectable source](#slideshow-with-a-selectable-source).

The selection is a list of content ids, kept in a trigger-based template
sensor. Home Assistant restores its state and attributes at startup, so the
list survives restarts. A second template sensor turns it into gallery images
using the URLs the integration's folder sensors publish (`file_urls`). Those
URLs carry a token that changes at each restart, which is why they are
recomputed rather than stored.

### configuration.yaml

```yaml
template:
  # The selection itself: one event toggles one content id. `selection:`
  # names the list, so each TV (or each list) only reacts to its own events.
  # `clear: true` empties it.
  - triggers:
      - trigger: event
        event_type: frame_art_selection_toggle
        event_data:
          selection: <tv>
    sensor:
      - name: Frame selection <tv>
        unique_id: frame_art_selection_<tv>
        state: >-
          {% set d = trigger.event.data %}
          {% set ids = [] if d.get('clear') else this.attributes.get('content_ids', []) | list %}
          {% set cid = d.get('content_id') %}
          {{ (ids if not cid else (ids | reject('eq', cid) | list if cid in ids else ids + [cid])) | count }}
        attributes:
          content_ids: >-
            {% set d = trigger.event.data %}
            {% set ids = [] if d.get('clear') else this.attributes.get('content_ids', []) | list %}
            {% set cid = d.get('content_id') %}
            {{ ids if not cid else (ids | reject('eq', cid) | list if cid in ids else ids + [cid]) }}

  # The same list as gallery images, rebuilt whenever a folder sensor changes.
  - sensor:
      - name: Frame selection images <tv>
        unique_id: frame_art_selection_images_<tv>
        state: >-
          {{ state_attr('sensor.frame_selection_<tv>', 'content_ids')
             | default([], true) | count }}
        attributes:
          images: >-
            {% set ids = state_attr('sensor.frame_selection_<tv>', 'content_ids')
               | default([], true) %}
            {% set ns = namespace(out=[]) %}
            {% for s in ['sensor.<tv>_personal', 'sensor.<tv>_store', 'sensor.<tv>_other'] %}
              {% for url in state_attr(s, 'file_urls') | default([], true) %}
                {% set cid = url.split('?')[0].split('/')[-1].rsplit('.', 1)[0] %}
                {% if cid in ids %}
                  {% set ns.out = ns.out + [{'path': url, 'content_id': cid, 'name': cid}] %}
                {% endif %}
              {% endfor %}
            {% endfor %}
            {{ ns.out }}
```

The two `name:`s give `sensor.frame_selection_<tv>` and
`sensor.frame_selection_images_<tv>`. Check the entity ids Home Assistant
actually gave them, and adjust the references if they differ.

**Two Frames?** Repeat both blocks for each one, with its own `selection:`
value in the trigger and its own `sensor.<tv>_personal` / `_store` /
`_other` in the images sensor. Without the `event_data` filter every
selection would react to every long-press.

### The toggle script

```yaml
script:
  frame_art_selection_toggle:
    alias: 'Frame Art: add to / remove from my selection'
    icon: mdi:playlist-star
    # Queued: two quick long-presses must both land, one after the other.
    mode: queued
    max: 25
    fields:
      content_id: {name: Content ID, required: true, selector: {text: }}
      selection: {name: Selection, required: true, selector: {text: }}
    sequence:
      - event: frame_art_selection_toggle
        event_data:
          content_id: '{{ content_id }}'
          selection: '{{ selection }}'
      - action: logbook.log
        data:
          name: Frame Art selection
          message: '{{ content_id }} toggled in the {{ selection }} selection'
```

To empty a selection, fire the event with `clear: true` (Developer tools →
Events, or an `event:` step):

```yaml
event_type: frame_art_selection_toggle
event_data:
  selection: <tv>
  clear: true
```

### Wiring it to the galleries

`hold_action` on the main gallery adds, `hold_action` on the selection gallery
removes: it is the same toggle. Long-press was free because it duplicated
double-tap in the default config. The card substitutes `{{content_id}}`
recursively, including inside `data.variables`.

```yaml
- type: custom:folder-gallery-card
  folders:
    - {name: Personal, folder_sensor: sensor.<tv>_personal}
    - {name: Favourites, folder_sensor: sensor.<tv>_store}
  frame_tv_entity: <media_player>
  tap_action: lightbox
  double_tap_action:
    perform_action: samsungtv_smart.art_select_image
    target: {entity_id: <media_player>}
    data: {content_id: '{{content_id}}'}
  hold_action:
    perform_action: script.turn_on
    target: {entity_id: script.frame_art_selection_toggle}
    data:
      variables:
        content_id: '{{content_id}}'
        selection: <tv>

- type: custom:folder-gallery-card
  title: My selection
  # The card reads the `images` attribute. Since 9.6.1 `folder_sensor:` (what
  # the visual editor writes) works too; on 9.6.0 it must be `sensor:`.
  sensor: sensor.frame_selection_images_<tv>
  frame_tv_entity: <media_player>
  tap_action: lightbox
  double_tap_action:
    perform_action: samsungtv_smart.art_select_image
    target: {entity_id: <media_player>}
    data: {content_id: '{{content_id}}'}
  hold_action:
    perform_action: script.turn_on
    target: {entity_id: script.frame_art_selection_toggle}
    data:
      variables:
        content_id: '{{content_id}}'
        selection: <tv>
```

`Selection` then works as a slideshow source (see
[Slideshow with a selectable source](#slideshow-with-a-selectable-source)),
which reads `content_ids` directly, and for the
[random artwork button](#random-artwork-from-favourites-and-personal-photos).

An artwork deleted from the TV disappears from the selection gallery on its
own: it no longer has a thumbnail, so the second sensor skips it. Its id stays
in `content_ids` until you toggle it again. The slideshow would still try to
pick it, and the TV ignores an unknown id. To clean the list up, fire
`frame_art_selection_toggle` with that id.

---

## Keep the gallery up to date

The integration fetches the thumbnail of the artwork on screen and of what it
uploads itself. Photos sent from the Samsung app and favourites added on the TV
need `art_get_thumbnails_batch`. Run it when art has been on for a while:

```yaml
automation:
  - alias: 'Frame Art: refresh the gallery'
    mode: single
    max_exceeded: silent
    triggers:
      - trigger: state
        entity_id: <media_player>
        attribute: art_mode_status
        to: 'on'
        for: '00:05:00'
    actions:
      - action: samsungtv_smart.art_get_thumbnails_batch
        target:
          entity_id: <media_player>
        data:
          personal_only: true
          cleanup_orphans: true     # also drops what was removed from the TV
      - delay: '00:00:30'
      - action: samsungtv_smart.art_get_thumbnails_batch
        target:
          entity_id: <media_player>
        data:
          favorites_only: true
          cleanup_orphans: true
      - delay: '00:00:02'
      - action: homeassistant.update_entity
        target:
          entity_id:
            - sensor.<tv>_personal
            - sensor.<tv>_store
```

Existing files are skipped, so a pass with nothing new is short. A fixed time
at night with a "TV is on" condition looks tidier but rarely runs, since the TV
is usually off then. A Frame in standby may still answer (both of ours did, about
three hours after being turned off), so dropping that condition can work too. If
the TV does not answer, nothing is deleted.

---

## Two Frames

| Once for all TVs | Once per TV |
|---|---|
| `script.frame_art_random_artwork`, `script.frame_art_auto_matte`, `script.frame_art_selection_toggle`: they receive the TV as a parameter | the automations: presence, music, brightness, slideshow, matte, gallery refresh |
| the `button_card_templates` of the dashboard | the slideshow helpers, the two selection sensors, one dashboard view |

- **An artwork id only exists on its own TV.** `MY_F0012` is another picture, or
  nothing, on the second Frame. Never list the artworks of one TV and send the
  result to the other: use the same `<tv>` everywhere in a copy.
- For the second view, duplicate the first one and replace the entity prefix.
  In the galleries, change `frame_tv_entity`, the `target` of each action and
  `selection:` too: a missed one acts on the wrong TV.
- The *Art library* page can be shared: with two Frames on, its card asks which
  one to send to.

---

## Platform pitfalls

Everything below cost a debugging round while building these recipes.

### Home Assistant

- **A `tile` card requires an `entity`.** Unlike `button`, it renders
  *Configuration error* without one. For an action-only tile, give it any
  sensible entity, add `hide_state: true`, and set `icon_tap_action` to the
  same action as `tap_action` — otherwise tapping the icon keeps the domain's
  default action (on an `input_boolean` "Stop" tile, that is a *toggle*, which
  turns the thing back on).
- **A script's service name is its `object_id`, not its entity id.** The UI
  assigns a numeric key, so a script created in the UI registers
  `script.1730000000000` even after you rename its entity id. Either define it
  in `scripts.yaml` with the key you want, or always call it as
  `script.turn_on` targeting the entity, passing parameters under
  `data.variables`.
- **`shell_command` has no shell.** The rendered line is split and exec'd, so
  `>`, `|` and `&&` do not work. It also never raises on a non-zero exit:
  capture `response_variable` and check `returncode` yourself.
- **A Folder sensor is named after the last path component.** Folder is set up
  in the UI on current Home Assistant (Settings → Devices & services → Add
  integration → Folder), and its sensors can be renamed there; the old
  `platform: folder` YAML ones could not. Two directories called `selection` still start out as
  `sensor.selection` and `sensor.selection_2`, so give each a distinct name.
- **The Folder form refuses a directory that does not exist** or is outside
  `allowlist_external_dirs`.
- **`rstrip` is not a Jinja filter**, it is a string method:
  `{{ (x | string).rstrip('/') }}`, not `{{ x | rstrip('/') }}`.
- **A `{% set %}` inside `{% if %}` does not survive the block.** Use
  `{% set ns = namespace(...) %}`.
- **A YAML folded scalar (`>`) turns newlines into spaces.** Worth knowing when
  you search-and-replace inside a template stored that way.

### custom:button-card

- **`template:` is a top-level key, not a `state[]` key.** Inside an entry of
  the `state:` list the valid keys are `operator`, `value`, `styles`, `icon`,
  `color`, `name`, `label`, `entity_picture`, `spin`, `id`. A `template:` there
  is silently ignored, so the condition evaluates and no style is applied.
  Put the `styles:` block inline in each state entry.

### This integration

- **`number.<tv>_art_mode_brightness` and `_art_mode_color_temperature` are
  `unavailable` unless art is actually on screen.** Outside Art Mode the TV
  either refuses the read or answers with defaults, so the entities go
  unavailable on purpose. The TV scale is 0–10, hence the 10% step.
- **`art_change_matte` does not refresh the panel.** Re-select the artwork with
  `show: true` after a ~1 s settle, and only while art is displaying.
- **The art services return `{"error": ...}` instead of raising.** Use
  `response_variable` if you want to know whether the TV accepted anything.
- **A response is filed under the TV's entity id**, as for any entity action:
  `result['media_player.my_frame'].artwork`, not `result.artwork`.
- **An unsupported `matte_id` is a silent no-op.** The 10 types × 16 colours
  listed here are the integration's fallback catalogue; your model may accept
  fewer. Ask it with `art_get_matte_list`.
- **Thumbnail layout.** The displayed artwork is written to
  `/config/.storage/samsungtv_smart/frame_art/<ENTRY_ID>/current.jpg` and
  overwritten in place; per-artwork thumbnails go to
  `<ENTRY_ID>/{store,personal,other}/<content_id>.jpg`, with `SAM-*` in
  `store`, `MY_F*` in `personal`. Up to 9.5.x this was under `www/frame_art/`,
  served without login; nothing there is used any more. Use the URLs the
  integration publishes (`current_thumbnail_url`, `file_urls`), never a
  `/local/frame_art/...` one.
- **The current artwork is a camera**: `camera.<tv>_current_artwork` (9.6.0+),
  for picture cards, notifications (`image: /api/camera_proxy/camera.<tv>_current_artwork`)
  and LLM Vision (`image_entity`). A hand-made *Local File* or *Generic Camera*
  on the old `www` file no longer finds it; **Settings → Repairs** names them.

---

## See Also

- **[Frame Art Guide](Frame_Art.md)** - Complete service documentation
- **[Frame Art Gallery Guide](Frame_Art_Gallery.md)** - Interactive Lovelace galleries
- **[A whole Frame page](examples/frame_art/lovelace-sections.yaml)** - These recipes put together in one sections dashboard
