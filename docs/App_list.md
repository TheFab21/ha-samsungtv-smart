# SamsungTV Smart - the application list

**You probably do not need one.** Leave **Configure → Advanced options →
Configure Applications** empty and the integration takes the apps from the TV:

- on newer sets (about 2024 and later, some earlier), from the home-screen tiles
  of the TV's quick-settings channel;
- on older sets, from the TV's installed-app list, when the TV answers it.

They then appear as sources and launch by the id the TV itself uses. The README
says [where the app list comes from](../README.md#where-the-app-list-comes-from-and-why-older-tvs-may-show-none)
in more detail.

Fill the list yourself only when the source list shows no apps, or when an app
you want is missing. **A list you fill in replaces the automatic one**: put in it
every app you want as a source, or empty it to go back to the TV's own list.

## Format

One `name: id` pair per line:

```yaml
Netflix: 3201907018807
Prime Video: 3201910019365
YouTube: 111299001912
```

The name is yours: it is what appears in the source list.

## Which id

Most apps have two ids, and both belong to the same app. They are not an "old"
and a "new" one:

| App | Numeric id | Package id |
|---|---|---|
| YouTube | `111299001912` | `9Ur5IzDKqV.TizenYouTube` |
| Netflix (recent) | `3201907018807` | `org.tizen.netflix-app` |
| Netflix (older) | `11101200001` | `RN1MCdNq8t.Netflix` |
| Prime Video (recent) | `3201910019365` | `org.tizen.primevideo` |
| Prime Video (older) | `3201512006785` | `org.tizen.ignition` |
| Disney+ | `3201901017640` | `MCmYXNxgcu.DisneyPlus` |
| Paramount+ | `3202110025305` | `rJyOSqC6Up.PPlusIntl` |
| Spotify | `3201606009684` | `rJeHak5zRg.Spotify` |
| Plex | `3201512006963` | `kIciSQlYEM.plex` |
| DAZN | `3201806016390` | `yu1NM3vHsU.DAZN` |

These are the pairs the integration knows. Ids can differ by model, region and
firmware.

**To check an id on your TV**, open this address in a browser on the same
network, with the TV on:

```
http://<TV_IP>:8001/api/v2/applications/3201907018807
```

A known id answers with the app's `name` and whether it is `running`; an unknown
one answers `404`.

Each kind has a weak point. A numeric id can stop launching after a firmware
update, without an error. A package id is steadier, but some TVs answer the
check above only for the numeric one, and then cannot tell the integration that
the app is running. If a launch does nothing with one id, try the other, then the
[App launch method](../README.md#app-launch-method-an-option--app-launching-only)
option.

## Two ids at once (SmartThings only)

`Prime Video: 3201910019365/org.tizen.primevideo` gives both: the first launches
the app and is the one the TV is asked about locally, the second is matched
against the running app SmartThings reports. This is only useful with
SmartThings, and only for an app missing from the table above: for those, the
integration already knows the second id.

Do not add `@run_app_rest` or another launch suffix to an id in this list. The
stored value is also what the TV is asked about to know which app is running, so
the app would never show as the current source.
