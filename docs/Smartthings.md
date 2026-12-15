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



***Benefits of Enabling SmartThings***
---------------

- Better states for running apps (read [app_list guide](https://github.com/ollo69/ha-samsungtv-smart/blob/master/docs/App_list.md) for more information)
- New keys available (read more below about [SmartThings Keys](https://github.com/ollo69/ha-samsungtv-smart/blob/master/docs/Smartthings.md#smartthings-keys))
- Shows TV channel names
- Shows accurate states for HDMI or TV input sources


***SmartThings Keys***
---------------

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
ST_MUTE|Mute/Unmute
ST_VOLUP|VolumeUp
ST_VOLDOWN|VolumeDown
ST_VOL1|VolumeLevel1
ST_VOL2|VolumeLevel2
...
ST_VOL100|VolumeLevel100
