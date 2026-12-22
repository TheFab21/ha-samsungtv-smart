# HomeAssistant - SamsungTV Smart Component

***Key Chaining Patterns***
---------------

Key codes can be chained with the `+` symbol. Keys are sent 0.5 s apart by
default. A number between two `+` symbols is a delay in milliseconds, kept
between 200 and 2000: `KEY_HOME+1500+KEY_RIGHT+KEY_ENTER`.

To hold a key down, add the time in milliseconds after a comma, up to 5000:
`KEY_RETURN,3000`.

```yaml
action: media_player.play_media
target:
  entity_id: media_player.samsung_tv
data:
  media_content_type: send_key
  media_content_id: KEY_HOME+1500+KEY_RIGHT+KEY_ENTER
```

**To change the input, do not start with these patterns.** They walk through the
TV's source menu, which differs by year and by what is plugged in. Try these
first, as sources or in a chain:

- `IP_HDMI1`, `IP_HDMI2`…: local, on TVs whose
  [IP Control](../README.md#local-source-selection-via-ip-control) can switch
  inputs;
- `KEY_HDMI1`, `KEY_HDMI2`…: local, not honoured by every model;
- `ST_TV`, `ST_HDMI1`…: through [SmartThings](./Smartthings.md#smartthings-keys),
  if it is configured.

This is a list of known and tested key chaining patterns. To see the complete list of known key codes, [check this list](./Key_codes.md)


**Switch to Live TV**

`KEY_EXIT+2000+KEY_TV+KEY_EXIT`


**Switch to first Source in List (2019 TV)**

`KEY_SOURCE+KEY_DOWN+KEY_UP+KEY_LEFT+KEY_LEFT+KEY_LEFT+KEY_ENTER`


**Switch to second Source in List (2019 TV)**

`KEY_SOURCE+KEY_DOWN+KEY_UP+KEY_LEFT+KEY_LEFT+KEY_LEFT+KEY_RIGHT+KEY_ENTER`


**Switch to third Source in List (2019 TV)**

`KEY_SOURCE+KEY_DOWN+KEY_UP+KEY_LEFT+KEY_LEFT+KEY_LEFT+KEY_RIGHT+KEY_RIGHT+KEY_ENTER`


**Switch to fourth Source in List (2019 TV)**

`KEY_SOURCE+KEY_DOWN+KEY_UP+KEY_LEFT+KEY_LEFT+KEY_LEFT+KEY_RIGHT+KEY_RIGHT+KEY_RIGHT+KEY_ENTER`


**Switch to first Source in List (2017 TV)**

`KEY_SOURCE+KEY_LEFT+KEY_LEFT+KEY_LEFT+KEY_ENTER`


**Switch to second Source in List (2017 TV)**

`KEY_SOURCE+KEY_LEFT+KEY_LEFT+KEY_LEFT+KEY_RIGHT+KEY_ENTER`


**Switch to third Source in List (2017 TV)**

`KEY_SOURCE+KEY_LEFT+KEY_LEFT+KEY_LEFT+KEY_RIGHT+KEY_RIGHT+KEY_ENTER`


**Switch to fourth Source in List (2017 TV)**

`KEY_SOURCE+KEY_LEFT+KEY_LEFT+KEY_LEFT+KEY_RIGHT+KEY_RIGHT+KEY_RIGHT+KEY_ENTER`

