# HomeAssistant - SamsungTV Smart Integration

## ***Enable SmartThings*** - Setup instructions

### SmartThings authentication

SmartThings is optional: the integration runs on its local channels without it.
Since 15 December 2026 every SmartThings method needs a **paid SmartThings API
plan** on your Samsung account. See
[SmartThings Authentication](../README.md#smartthings-authentication) in the
main guide for the two supported methods (OAuth2, or a link to the
[native HA SmartThings integration](https://www.home-assistant.io/integrations/smartthings/)).

**Personal Access Tokens are no longer supported** (since 9.13.0). An entry
still configured with one runs local only and raises an alert in
**Settings → Repairs** with the steps to follow: without a plan, choose
**Reconfigure → Authentication → No SmartThings (local only)** and set *Power On
Method* to Wake-on-LAN or IP Control.

If the integration can no longer refresh its OAuth2 token (revoked, expired, or
rotated server-side), it raises an alert in **Settings → Repairs**
("SmartThings authentication failed for …") with the steps to re-authenticate.
The alert clears automatically once authentication is restored.

#### SmartThings Device ID

If during configuration flow automatic detection of SmartThings device ID fails, a new configuration page will open requesting you to manual
insert it.
To identify your TV device ID use the following steps:

- Go [here](https://my.smartthings.com/advanced/devices) and login with your SmartThings credential
- Click on the name of your TV from the list of available devices
- In the new page search the column called `Device ID`
- Copy the value (is a UUID code) and paste it in the HomeAssistant configuration page



***What SmartThings adds***
---------------

Power, volume, sources, apps, picture and sound modes and Art Mode work locally.
How much of that a TV offers depends on its model and on
[IP Control](../README.md#reconfigure) being paired. SmartThings is the only
source for:

- power and energy metering, when the TV reports it;
- ambient light in **lux** on a Frame with a light sensor (its 0-10 *level* is
  read locally);
- Hue Sync;
- TV channel **names** reported by the TV. Without SmartThings, IP Control gives
  the channel number and you can map
  [numbers to names](../README.md#channel-names-and-logos-without-smartthings)
  yourself.

It is also a fallback for the picture mode, the sound mode and the input on TVs
where the local channels do not give them, and it adds the
[SmartThings keys](#smartthings-keys) below.

Every call counts against your SmartThings plan:
[SmartThings API usage & polling](SmartThings_API_Usage.md) lists what is read
from where and how to reduce it.


## SmartThings Keys

Usable as a source in **Configure → Advanced options → Configure Sources**, or in
`media_player.play_media` with `media_content_type: send_key`. They go through
the cloud and count as SmartThings calls.

When SmartThings is not configured or not available, `ST_TV`, `ST_HDMI<n>`,
`ST_CHUP`, `ST_CHDOWN`, `ST_VOLUP` and `ST_VOLDOWN` fall back to the matching
local key. The others have no local equivalent. For source switching that never
needs the cloud, see
[Which channel a source key uses](../README.md#which-channel-a-source-key-uses).

*Input Keys*
____________
Key|Description
---|-----------
ST_TV|TV
ST_VD:`src`|`src`
ST_HDMI1|HDMI1
ST_HDMI2|HDMI2
ST_HDMI3|HDMI3
ST_HDMI4|HDMI4
...


With ST_VD:`src` replace `src` with the name of the source you want activate


*Channel Keys*
______________
Key|Description
---|-----------
ST_CHUP|ChannelUp
ST_CHDOWN|ChannelDown
ST_CH1|Channel1
ST_CH2|Channel2
ST_CH3|Channel3
...

*Volume Keys*
______________
Key|Description
---|-----------
ST_MUTE|Mute (on, not a toggle)
ST_UNMUTE|Unmute
ST_VOLUP|VolumeUp
ST_VOLDOWN|VolumeDown
ST_VOL1|VolumeLevel1
ST_VOL2|VolumeLevel2
...
ST_VOL100|VolumeLevel100
