"""Samsung TV Smart - Select entities."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import json
import logging
import re
import time
from typing import Any, NamedTuple

from homeassistant.components.select import SCAN_INTERVAL, SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    CONF_HOST,
    CONF_ID,
    CONF_NAME,
    CONF_PORT,
    CONF_TOKEN,
    STATE_OFF,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.restore_state import (
    ExtraStoredData,
    RestoredExtraData,
    RestoreEntity,
)
from homeassistant.helpers.storage import Store

from .api.art import SamsungTVAsyncArt, parse_matte_options
from .api.ipcontrol import (
    COLOR_TONE_OPTIONS,
    PICTURE_MODE_OPTIONS,
    SamsungIPControl,
    SamsungIPControlAuthError,
    SamsungIPControlError,
    SamsungIPControlModeLockedError,
    SamsungIPControlUnsupportedError,
    resolve_speaker_select_option,
)
from .api.mobilebff import (
    SETTING_APPLIED,
    SETTING_UNREPORTED,
    SamsungMobileBFF,
    SettingLayer,
    apps_from_data,
    apps_to_data,
    picture_mode_ocf,
)
from .api.shared_read import shared_json_get
from .art_select_cache import ArtSelectCache
from .const import (
    AUTH_METHOD_OAUTH,
    CONF_API_KEY,
    CONF_AUTH_METHOD,
    CONF_DEVICE_ID,
    CONF_ENABLE_IP_CONTROL,
    CONF_IP_CONTROL_TOKEN,
    CONF_IS_FRAME_TV,
    CONF_OAUTH_TOKEN,
    CONF_WS_NAME,
    DATA_ART_API,
    DATA_CFG,
    DATA_MOBILEBFF,
    DATA_PICTURE_MODE_SETTLE,
    DEFAULT_APP,
    DEFAULT_PORT,
    DOMAIN,
    WS_PREFIX,
    ip_control_port,
)
from .ip_settings import IP_SELECTS, IPSetting, IPSettingEntity
from .picture_mode_keys import (
    PICTURE_MODE_GENERATED_OPTION,
    picture_mode_ip_base,
    picture_mode_ip_is_generated,
    picture_mode_ip_value,
    picture_mode_ip_variant,
    picture_mode_slug,
)
from .shared_ip import ReadDeadline, shared_field, state_coordinator
from .token_notify import METHOD_IP_CONTROL, clear_token_problem, notify_token_problem

_LOGGER = logging.getLogger(__name__)

# Discovery retry settings. Time spent waiting for a sleeping Frame does not
# consume the active-TV retry budget.
_RETRY_INTERVAL = 30  # seconds between checks/retries
_MAX_RETRIES = 10  # give up after 10 failed requests while the TV is reachable

# See _art_app_rest.
ART_ASLEEP = "asleep"
ART_IDLE = "idle"

# A generated picture-mode code read within this many seconds of a media-player
# source change is not trusted as a content code: an app switch briefly reports
# a home-screen id the TV never accepts for a set (#397).
_SOURCE_SETTLE_SECONDS = 10

# Matte catalogue to fall back on when the TV never answers get_matte_list.
# A 2019 Frame (art API 0.97, #315) does not serve that enumeration, so the
# Matte Type / Matte Color selects would otherwise stay stuck on a single
# option ("none"/"polar") and be unusable. The matte set is effectively a
# Samsung constant across Frames — this is the exact list newer Frames return
# from get_matte_list. The TV still validates an applied matte via change_matte,
# so an option its firmware does not support is simply a no-op there.
_MATTE_TYPES_FALLBACK = [
    "none",
    "modernthin",
    "modern",
    "modernwide",
    "flexible",
    "shadowbox",
    "panoramic",
    "triptych",
    "mix",
    "squares",
]
# How long a matte the user just applied wins over the Frame Art sensor's
# published one. Home Assistant re-reads a polled entity right after a service
# call, and the sensor only picks the new matte up on its next art poll, so
# without this the select would jump back to the old matte for a few seconds.
# If the TV never reports the new matte in that window, the sensor wins again.
MATTE_PENDING_GRACE = 20.0

_MATTE_COLORS_FALLBACK = [
    "black",
    "neutral",
    "antique",
    "warm",
    "polar",
    "sand",
    "seafoam",
    "sage",
    "burgandy",
    "navy",
    "apricot",
    "byzantine",
    "lavender",
    "redorange",
    "skyblue",
    "turquoise",
]

# SmartThings REST API
_API_DEVICES = "https://api.smartthings.com/v1/devices"


def _ip_control_active(entry: ConfigEntry) -> bool:
    """True when IP Control is paired AND enabled in the options."""
    return bool(entry.data.get(CONF_IP_CONTROL_TOKEN)) and entry.options.get(
        CONF_ENABLE_IP_CONTROL, True
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Samsung TV select entities from config entry."""
    config = hass.data[DOMAIN][entry.entry_id][DATA_CFG]
    host = config[CONF_HOST]
    port = config.get(CONF_PORT, DEFAULT_PORT)
    token = config.get(CONF_TOKEN)
    ws_name = config.get(CONF_WS_NAME, "HomeAssistant")
    device_unique_id = config.get(CONF_ID, entry.entry_id)
    device_name = config.get(CONF_NAME) or entry.title or host

    if _ip_control_active(entry):
        # A prior SmartThings-only setup registered a SamsungTVSTMediaOutputSelect
        # (name "Speaker Select"). Once IP Control is paired that entity is no
        # longer created, but its registry entry lingers as a dead
        # select.<tv>_speaker_select with no live object behind it: it never
        # updates, homeassistant.update_entity is a no-op on it, and it keeps the
        # base entity_id, forcing the live IP speaker select onto
        # select.<tv>_speaker_select_2 (#261). Remove the stale entry so the
        # local speaker select is the only one and can own the base id.
        registry = er.async_get(hass)
        stale_id = registry.async_get_entity_id(
            "select", DOMAIN, f"{device_unique_id}_st_media_output"
        )
        if stale_id:
            registry.async_remove(stale_id)
            _LOGGER.debug(
                "Removed stale SmartThings speaker select %s now that IP Control "
                "is paired for %s",
                stale_id,
                device_name,
            )
        async_add_entities(
            [
                SamsungTVIPControlColorToneSelect(
                    hass, entry, host, device_name, device_unique_id
                ),
                SamsungTVIPControlSpeakerSelect(
                    hass, entry, host, device_name, device_unique_id
                ),
            ],
            True,
        )
        _LOGGER.debug(
            "IP Control color tone + speaker selects created for %s", device_name
        )
        # Expert picture selects (disabled by default; see ip_settings.py).
        async_add_entities(
            [
                SamsungTVIPSettingSelect(
                    hass, entry, host, device_name, device_unique_id, setting
                )
                for setting in IP_SELECTS
            ],
            False,
        )

    session = async_get_clientsession(hass)

    entities = []

    # ── Frame TV Matte selects ────────────────────────────────────────────
    # Reuse shared art_api if already created by sensor.py, otherwise create one
    art_api = hass.data[DOMAIN][entry.entry_id].get(DATA_ART_API)
    if not art_api:
        art_api = SamsungTVAsyncArt(
            host=host,
            port=port,
            token=token,
            session=session,
            timeout=5,
            name=f"{WS_PREFIX} {ws_name} Art Select",
        )

    # Use persisted flag if available, otherwise probe live
    is_frame_tv_cached = entry.data.get(CONF_IS_FRAME_TV, False)
    if is_frame_tv_cached:
        is_frame_supported = True
    else:
        try:
            async with asyncio.timeout(5):
                is_frame_supported = await art_api.supported()
        except Exception:
            is_frame_supported = False

    matte_type_select = None
    matte_color_select = None
    art_cache = ArtSelectCache(hass, entry.entry_id)
    if is_frame_supported:
        await art_cache.async_load()
        matte_type_select = SamsungTVMatteTypeSelect(
            hass, entry, art_api, device_name, device_unique_id, art_cache
        )
        matte_color_select = SamsungTVMatteColorSelect(
            hass, entry, art_api, device_name, device_unique_id, art_cache
        )
        entities.extend([matte_type_select, matte_color_select])

    # ── Picture Mode select (SmartThings) ─────────────────────────────────
    api_key = config.get(CONF_API_KEY)
    device_id = config.get(CONF_DEVICE_ID)
    auth_method = config.get(CONF_AUTH_METHOD)
    if auth_method == AUTH_METHOD_OAUTH and not api_key:
        oauth_token = config.get(CONF_OAUTH_TOKEN)
        if oauth_token and isinstance(oauth_token, dict):
            api_key = oauth_token.get("access_token")

    # The TV's quick-settings channel: the picture modes the current input
    # offers, and the current one, pushed locally (see api/mobilebff.py).
    # Opened only while the TV is in normal viewing, where the list matters.
    #
    # The home-screen app list also comes from this channel, so on a Frame
    # (which never answers the legacy WebSocket app-list request) the apps are
    # unknown until the TV is next watched after a restart — they vanish from
    # the source list in the meantime. Cache the last list on disk and seed the
    # client with it, so the apps are a source immediately, and refresh it
    # whenever a live read brings a different list.
    app_store = Store(hass, 1, f"{DOMAIN}_apps_{entry.entry_id}")
    cached = await app_store.async_load()
    initial_apps = apps_from_data(
        cached.get("apps") if isinstance(cached, dict) else None
    )

    @callback
    def _save_apps(apps) -> None:
        app_store.async_delay_save(lambda: {"apps": apps_to_data(apps)}, 5)

    mobilebff = SamsungMobileBFF(
        session,
        host,
        f"{WS_PREFIX} {ws_name} Settings",
        lambda: _tv_normal_viewing(hass, entry.entry_id),
        initial_apps=initial_apps,
        on_apps_changed=_save_apps,
    )
    # Shared with the media player (local input switch and sound mode).
    hass.data[DOMAIN][entry.entry_id][DATA_MOBILEBFF] = mobilebff

    if api_key and device_id:
        picture_mode_select = SamsungTVPictureModeSelect(
            hass=hass,
            entry=entry,
            device_name=device_name,
            device_unique_id=device_unique_id,
            api_key=api_key,
            device_id=device_id,
            session=session,
            mobilebff=mobilebff,
        )
        entities.append(picture_mode_select)
        _LOGGER.debug("Picture Mode select entity created for %s", device_name)
        # Speaker output via SmartThings (samsungvd.mediaOutput) — cloud
        # fallback only: when IP Control is paired the local select above
        # already covers it (with richer options, e.g. eARC receivers).
        if not _ip_control_active(entry):
            entities.append(
                SamsungTVSTMediaOutputSelect(
                    hass=hass,
                    entry=entry,
                    device_name=device_name,
                    device_unique_id=device_unique_id,
                    api_key=api_key,
                    device_id=device_id,
                    session=session,
                )
            )
            _LOGGER.debug("SmartThings media output select created for %s", device_name)
    else:
        picture_mode_select = None
        if _ip_control_active(entry):
            # Local picture mode via pictureModeControl. Only offered when
            # SmartThings is absent so one TV never carries two picture-mode
            # selects; with SmartThings configured its select keeps the
            # per-input mode list and the service it calls tries IP Control
            # first anyway. The entity polls only in normal viewing (the
            # method answers -32601 while art is on screen) and stays
            # unavailable on TVs that lack it, instead of being added only
            # after a successful probe — that would hide it until the TV is
            # on for the first time.
            async_add_entities(
                [
                    SamsungTVIPControlPictureModeSelect(
                        hass,
                        entry,
                        host,
                        device_name,
                        device_unique_id,
                        mobilebff=mobilebff,
                    )
                ],
                True,
            )
            _LOGGER.debug("IP Control picture mode select created for %s", device_name)
        else:
            _LOGGER.debug(
                "SmartThings not configured for %s, skipping Picture Mode select",
                device_name,
            )

    # The media player's sources as a select: the Home Assistant mobile app's
    # media player dialog showed only the current source of the list.
    entities.append(SamsungTVSourceSelect(hass, entry, device_name, device_unique_id))

    if entities:
        async_add_entities(entities)

    # ── Background tasks ──────────────────────────────────────────────────
    if matte_type_select and matte_color_select:
        entry.async_create_background_task(
            hass,
            _load_matte_options(
                hass,
                entry,
                art_api,
                matte_type_select,
                matte_color_select,
                known=art_cache.get("matte_type") is not None,
            ),
            f"samsungtv_matte_options_{entry.entry_id}",
        )

    # One select per quick setting the TV reports, added the first time it
    # reports it: a TV without the channel, or without a given setting, gets
    # no entity that could never work.
    quick_layers = dict(QUICK_SETTING_LAYERS)
    if _ip_control_active(entry):
        # The IP Control color tone select already covers it.
        quick_layers.pop("s/setting.layer.colortone", None)
    added_layers: set[str] = set()

    @callback
    def _quick_setting_seen(layer: SettingLayer) -> None:
        key = quick_layers.get(layer.layer_id)
        if key is None or layer.layer_id in added_layers:
            return
        if not quick_setting_is_choice(layer):
            return
        added_layers.add(layer.layer_id)
        async_add_entities(
            [
                SamsungTVQuickSettingSelect(
                    mobilebff, layer.layer_id, key, device_name, device_unique_id
                )
            ]
        )

    entry.async_on_unload(mobilebff.add_layer_listener(_quick_setting_seen))

    # Cancelled with the entry on unload, which closes the socket.
    mobilebff.start(
        lambda coro: entry.async_create_background_task(
            hass, coro, f"samsungtv_quick_settings_{entry.entry_id}"
        )
    )

    if picture_mode_select:
        hass.async_create_background_task(
            _load_picture_mode_options(hass, picture_mode_select),
            f"samsungtv_picture_mode_options_{entry.entry_id}",
        )

    if is_frame_supported:
        # Tied to the entry: it may wait for Art Mode for as long as HA runs.
        entry.async_create_background_task(
            hass,
            _load_motion_options(
                hass,
                art_api,
                device_name,
                device_unique_id,
                async_add_entities,
                entry,
                art_cache,
            ),
            f"samsungtv_motion_options_{entry.entry_id}",
        )


# ══════════════════════════════════════════════════════════════════════════
# Background loaders
# ══════════════════════════════════════════════════════════════════════════


def _frame_art_api_active(hass: HomeAssistant, entry_id: str) -> bool:
    """Return True when local state says the Frame Art API should be reachable.

    Normal viewing reports media_player=on. Frame models differ in Art Mode:
    some remain media_player=on, while 2025 Frames may report media_player=off
    with ``art_mode_status=on``.

    Trust the published Art Mode verdict before treating media_player=off as
    a sleeping panel. Do not re-derive this from device_info PowerState here:
    a 2025 Frame may report PowerState="standby" while Art Mode is actually ON.

    Missing, unknown and unavailable entities are not evidence that the panel
    is reachable. Scan all media_player entities for the config entry so a
    stale duplicate cannot veto a live one.
    """
    registry = er.async_get(hass)

    for entity in registry.entities.get_entries_for_config_entry_id(entry_id):
        if entity.domain != "media_player":
            continue

        state = hass.states.get(entity.entity_id)
        if state is None or state.state in ("unavailable", "unknown"):
            continue

        if state.attributes.get("art_mode_status") == "on":
            return True

        if state.state != STATE_OFF:
            return True

    return False


def _art_app_rest(hass: HomeAssistant, entry_id: str) -> str | None:
    """Why the art app is not expected to answer, or None when it may.

    ``ART_ASLEEP`` is a TV that is off, ``ART_IDLE`` one that is on and says Art
    Mode is off. Some Frames still answer in the second case, others stop after a
    while. Only positive evidence counts: an unknown state is None.
    """
    rest = None
    registry = er.async_get(hass)
    for entity in registry.entities.get_entries_for_config_entry_id(entry_id):
        if entity.domain != "media_player":
            continue
        state = hass.states.get(entity.entity_id)
        if state is None or state.state in ("unavailable", "unknown"):
            continue
        art_mode = state.attributes.get("art_mode_status")
        if art_mode == "on":
            return None
        if state.state == STATE_OFF:
            rest = rest or ART_ASLEEP
        elif art_mode == "off":
            rest = ART_IDLE
        else:
            return None
    return rest


def _frame_media_players_disabled(hass: HomeAssistant, entry_id: str) -> bool:
    """True only when every registered media_player is explicitly disabled.

    An empty registry during startup is not evidence of a disabled entity.
    """
    registry = er.async_get(hass)
    players = [
        entity
        for entity in registry.entities.get_entries_for_config_entry_id(entry_id)
        if entity.domain == "media_player"
    ]
    return bool(players) and all(entity.disabled_by is not None for entity in players)


async def _load_matte_options(
    hass: HomeAssistant,
    entry: ConfigEntry,
    art_api: SamsungTVAsyncArt,
    type_select: "SamsungTVMatteTypeSelect",
    color_select: "SamsungTVMatteColorSelect",
    known: bool = False,
) -> None:
    """Fetch matte options after the Frame is locally known to be awake.

    While the TV shows something else than art, it is asked once, or not at all
    when the options are ``known`` from before the restart: insisting on an art
    app that is not answering only trips the channel's wedge breaker.
    """
    attempt = 0
    deferred_logged = False
    fallback_loaded = False
    asked = known

    while attempt < _MAX_RETRIES:
        if not _frame_art_api_active(hass, entry.entry_id):
            if _frame_media_players_disabled(hass, entry.entry_id):
                if not fallback_loaded:
                    _LOGGER.info(
                        "Media player disabled for %s; using built-in matte catalogue",
                        entry.title,
                    )
                    # Only populate options. Reading the current matte here
                    # would contact a potentially sleeping Frame.
                    type_select.set_options(list(_MATTE_TYPES_FALLBACK))
                    color_select.set_options(list(_MATTE_COLORS_FALLBACK))
                    fallback_loaded = True
            elif not deferred_logged:
                _LOGGER.debug(
                    "Deferring matte option discovery for %s while Frame is asleep",
                    entry.title,
                )
                deferred_logged = True

            await asyncio.sleep(_RETRY_INTERVAL)
            continue

        deferred_logged = False
        if _art_app_rest(hass, entry.entry_id) == ART_IDLE:
            if asked:
                if not known and not fallback_loaded:
                    type_select.set_options(list(_MATTE_TYPES_FALLBACK))
                    color_select.set_options(list(_MATTE_COLORS_FALLBACK))
                    fallback_loaded = True
                await asyncio.sleep(_RETRY_INTERVAL)
                continue
        else:
            attempt += 1
        asked = True

        try:
            async with asyncio.timeout(10):
                matte = await art_api.get_matte_list(include_color=True)

            if matte is None:
                # No answer (silent channel or its cooldown), not "no mattes":
                # retry, then fall back to the catalogue — never log [] | []
                # and leave the selects stuck on one option (#402).
                _LOGGER.debug(
                    "Matte list not answered (attempt %d/%d), retrying in %ds",
                    attempt,
                    _MAX_RETRIES,
                    _RETRY_INTERVAL,
                )
                await asyncio.sleep(_RETRY_INTERVAL)
                continue

            matte_types, matte_colors = matte

            type_options, color_options = parse_matte_options(matte_types, matte_colors)

            if type_options:
                type_select.set_options(type_options)
            if color_options:
                color_select.set_options(color_options)

            _LOGGER.info(
                "Matte selects populated — types: %s | colors: %s",
                type_options,
                color_options,
            )

            # Now that the option lists are known, read the TV's current
            # matte so the selects reflect the real state. Before the option
            # lists exist, _parse_matte_id cannot match the actual matte and
            # the selects would remain on their defaults. This is not merely
            # cosmetic: an automation re-applying the bogus "none" value could
            # wipe the real matte on every restart.
            await type_select.async_refresh_current()
            await color_select.async_refresh_current()
            return

        except asyncio.TimeoutError:
            _LOGGER.debug(
                "Timeout fetching matte list (attempt %d/%d), retrying in %ds",
                attempt,
                _MAX_RETRIES,
                _RETRY_INTERVAL,
            )
        except Exception as ex:
            _LOGGER.debug(
                "Error fetching matte list (attempt %d/%d): %s",
                attempt,
                _MAX_RETRIES,
                ex,
            )

        await asyncio.sleep(_RETRY_INTERVAL)

    # The TV never answered get_matte_list (e.g. a 0.97 Frame that does not
    # implement the enumeration, #315). Seed the selects from the known Samsung
    # matte catalogue so they are usable instead of stuck on a single option,
    # then read back the current matte against it.
    _LOGGER.warning(
        "Could not populate matte options after %d attempts; "
        "falling back to the built-in matte catalogue",
        _MAX_RETRIES,
    )
    type_select.set_options(list(_MATTE_TYPES_FALLBACK))
    color_select.set_options(list(_MATTE_COLORS_FALLBACK))
    await type_select.async_refresh_current()
    await color_select.async_refresh_current()


async def _load_picture_mode_options(
    hass: HomeAssistant,
    select_entity: "SamsungTVPictureModeSelect",
) -> None:
    """Fetch picture mode list from SmartThings, with retries."""
    for attempt in range(_MAX_RETRIES):
        try:
            async with asyncio.timeout(10):
                await select_entity.async_fetch_picture_modes()

            if select_entity.options:
                _LOGGER.info(
                    "Picture mode select populated — modes: %s",
                    select_entity.options,
                )
                return

        except asyncio.TimeoutError:
            _LOGGER.debug(
                "Timeout fetching picture modes (attempt %d/%d), retrying in %ds",
                attempt + 1,
                _MAX_RETRIES,
                _RETRY_INTERVAL,
            )
        except Exception as ex:
            _LOGGER.debug(
                "Error fetching picture modes (attempt %d/%d): %s",
                attempt + 1,
                _MAX_RETRIES,
                ex,
            )

        await asyncio.sleep(_RETRY_INTERVAL)

    _LOGGER.warning(
        "Could not populate picture mode options after %d attempts", _MAX_RETRIES
    )


def _parse_artmode_setting_options(item: dict) -> list[str]:
    """Build the option list for a get_artmode_settings item.

    `valid_values` is reported by the TV as a JSON-encoded string (e.g.
    '["off","60","120","180","240"]'), not an actual list — feeding it
    straight into list() explodes it into one option per character.
    Settings without valid_values (e.g. motion_sensitivity) instead report
    a numeric min/max range, so fall back to that.
    """
    valid_values = item.get("valid_values")
    if isinstance(valid_values, str):
        try:
            parsed = json.loads(valid_values)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, list):
            return [str(v) for v in parsed]
    elif isinstance(valid_values, list):
        return [str(v) for v in valid_values]

    item_min, item_max = item.get("min"), item.get("max")
    if item_min is not None and item_max is not None:
        try:
            return [str(v) for v in range(int(item_min), int(item_max) + 1)]
        except (TypeError, ValueError):
            pass

    current = item.get("value")
    return [str(current)] if current is not None else []


def _art_supports(device_info: dict | None, flag: str) -> bool | None:
    """Read a ``support_*`` flag from art device_info; None when it is unknown.

    The TV reports the flags as the strings ``"TRUE"``/``"FALSE"``. None means
    the channel did not answer get_device_info, or the flag is absent — not the
    same as a definite "no".
    """
    if not isinstance(device_info, dict) or flag not in device_info:
        return None
    return str(device_info.get(flag)).strip().upper() == "TRUE"


async def _load_motion_options(
    hass: HomeAssistant,
    art_api: SamsungTVAsyncArt,
    device_name: str,
    device_unique_id: str,
    async_add_entities: AddEntitiesCallback,
    entry: ConfigEntry,
    cache: ArtSelectCache | None = None,
) -> None:
    """Probe Art Mode motion sensor settings and create selects only if present.

    Not every Frame model has a motion/ambient-light sensor. The TV's own
    ``get_device_info`` reports ``support_motion_sensor`` /
    ``support_brightness_sensor``: those tell a model that truly has no sensor
    apart from a channel that merely did not answer yet, so a silent channel at
    setup is retried instead of being written off as "no such sensor" (#402).

    The selects the TV reported before a restart are created at once from
    ``cache``. The TV is then read when it can be expected to answer: never while
    it is off, and at most once while it shows something else than art. That wait
    has no limit, so turning Art Mode on hours later still brings the selects.
    """

    def _make(cls, options: list[str], value) -> SamsungTVArtMotionSelectBase:
        return cls(
            hass, entry, art_api, device_name, device_unique_id, options, value, cache
        )

    selects: dict[str, SamsungTVArtMotionSelectBase] = {}
    for cls in (
        SamsungTVArtMotionSensitivitySelect,
        SamsungTVArtMotionTimerSelect,
        SamsungTVArtBrightnessSensorSelect,
    ):
        if cache and (kept := cache.get(cls._setting_name)) is not None:
            selects[cls._setting_name] = _make(cls, *kept)
    if selects:
        async_add_entities(list(selects.values()))
        # Let the media player report what the TV is showing first.
        await asyncio.sleep(_RETRY_INTERVAL)

    attempt = 0
    asked = bool(selects)
    while attempt < _MAX_RETRIES:
        rest = _art_app_rest(hass, entry.entry_id)
        if rest == ART_ASLEEP or (rest == ART_IDLE and asked):
            await asyncio.sleep(_RETRY_INTERVAL)
            continue
        asked = True
        if rest is None:
            attempt += 1
        try:
            async with asyncio.timeout(10):
                device_info = await art_api.get_device_info()
                if device_info is None and rest == ART_IDLE:
                    _LOGGER.debug(
                        "The art app of %s does not answer outside Art Mode; "
                        "waiting for Art Mode",
                        device_name,
                    )
                    continue
                sensitivity_item = await art_api.get_artmode_settings(
                    "motion_sensitivity"
                )
                timer_item = await art_api.get_artmode_settings("motion_timer")
                brightness_sensor_item = await art_api.get_artmode_settings(
                    "brightness_sensor_setting"
                )

            supports_motion = _art_supports(device_info, "support_motion_sensor")
            supports_brightness = _art_supports(
                device_info, "support_brightness_sensor"
            )

            # A set whose art app says it has no sensor still answers the
            # setting reads: the 2026 Micro RGB R95H (support_motion_sensor and
            # support_brightness_sensor both FALSE) returns motion_sensitivity
            # "false", motion_timer 240 and brightness_sensor_setting on - the
            # settings exist in the firmware, the hardware behind them does
            # not, and the Motion Sensitivity select built from them had
            # "false" as its only option. The flags are the TV's own word on
            # the hardware (that is why #402 reads them), so a definite FALSE
            # discards the matching answers; None (the channel did not say)
            # keeps the controls the TV answered, as before. Motion Timer is
            # Sleep After, "off after N minutes without motion" in Samsung's
            # words, so it follows the motion flag.
            if supports_motion is False:
                sensitivity_item = None
                timer_item = None
            if supports_brightness is False:
                brightness_sensor_item = None

            answered: list[tuple[type, list[str], Any]] = []

            if isinstance(sensitivity_item, dict) and sensitivity_item.get("value"):
                answered.append(
                    (
                        SamsungTVArtMotionSensitivitySelect,
                        _parse_artmode_setting_options(sensitivity_item),
                        sensitivity_item.get("value"),
                    )
                )

            if isinstance(timer_item, dict) and timer_item.get("value"):
                answered.append(
                    (
                        SamsungTVArtMotionTimerSelect,
                        _parse_artmode_setting_options(timer_item),
                        timer_item.get("value"),
                    )
                )

            # Brightness sensor is on/off; the TV reports a value but no
            # valid_values, so the option list is fixed (the only accepted
            # values per the firmware).
            if (
                isinstance(brightness_sensor_item, dict)
                and brightness_sensor_item.get("value") is not None
            ):
                answered.append(
                    (
                        SamsungTVArtBrightnessSensorSelect,
                        ["off", "on"],
                        str(brightness_sensor_item.get("value")),
                    )
                )

            if answered:
                entities = []
                for cls, options, value in answered:
                    if (select := selects.get(cls._setting_name)) is not None:
                        select.set_from_tv(options, value)
                    else:
                        entities.append(_make(cls, options, value))
                if entities:
                    async_add_entities(entities)
                    _LOGGER.info(
                        "Art Mode motion selects created for %s: %s",
                        device_name,
                        [e._setting_name for e in entities],
                    )
                return

            # Nothing to create. Decide whether that is final or just a channel
            # that has not answered yet (#402).
            channel_silent = (
                device_info is None
                and sensitivity_item is None
                and timer_item is None
                and brightness_sensor_item is None
            )
            supported_but_unread = (
                supports_motion is True or supports_brightness is True
            )
            if (channel_silent or supported_but_unread) and attempt < _MAX_RETRIES:
                _LOGGER.debug(
                    "Art Mode motion/brightness settings not ready for %s "
                    "(attempt %d/%d; support_motion=%s support_brightness=%s), "
                    "retrying in %ds",
                    device_name,
                    attempt,
                    _MAX_RETRIES,
                    supports_motion,
                    supports_brightness,
                    _RETRY_INTERVAL,
                )
                await asyncio.sleep(_RETRY_INTERVAL)
                continue

            if supports_motion is False and supports_brightness is False:
                _LOGGER.info(
                    "TV %s reports no motion/brightness sensor "
                    "(support_motion_sensor and support_brightness_sensor are "
                    "FALSE), so the Motion Sensitivity, Motion Timer and "
                    "Brightness Sensor controls are intentionally not created. "
                    "This is expected on TVs without the sensor; it is not "
                    "an error.",
                    device_name,
                )
            else:
                _LOGGER.info(
                    "TV %s did not report any Art Mode motion/brightness sensor "
                    "settings (motion_sensitivity, motion_timer, "
                    "brightness_sensor_setting) after %d attempts — the controls "
                    "are not created. If the TV does have the sensor, reload the "
                    "entry once its art channel is answering again.",
                    device_name,
                    _MAX_RETRIES,
                )
            return

        except asyncio.TimeoutError:
            _LOGGER.debug(
                "Timeout fetching motion settings (attempt %d/%d), retrying in %ds",
                attempt,
                _MAX_RETRIES,
                _RETRY_INTERVAL,
            )
        except Exception as ex:
            _LOGGER.debug(
                "Error fetching motion settings (attempt %d/%d): %s",
                attempt,
                _MAX_RETRIES,
                ex,
            )

        await asyncio.sleep(_RETRY_INTERVAL)

    _LOGGER.debug(
        "Could not probe Art Mode motion settings after %d attempts "
        "(TV likely does not support a motion sensor)",
        _MAX_RETRIES,
    )


# ══════════════════════════════════════════════════════════════════════════
# IP Control Color Tone
# ══════════════════════════════════════════════════════════════════════════


def _tv_normal_viewing(hass: HomeAssistant, entry_id: str) -> bool:
    """True when the TV is on for normal viewing (not off, not Art Mode).

    The IP Control picture and speaker methods answer -32601 outside normal
    viewing, so polling them while the TV is off or showing art is pointless —
    and on a TV that has left the network it is expensive: the connection
    attempt costs CMD_TIMEOUT plus the weak-DH retry, ~7.8 s measured, against
    0.15 s awake. Entities that poll independently take the per-host lock one
    after another, so two of them are enough to push a single update past Home
    Assistant's 10 s per-entity threshold (#248).
    """
    registry = er.async_get(hass)
    for entity in registry.entities.get_entries_for_config_entry_id(entry_id):
        if entity.domain != "media_player":
            continue
        state = hass.states.get(entity.entity_id)
        if state is None or state.state in (STATE_OFF, "unavailable", "unknown"):
            return False
        return state.attributes.get("art_mode_status") != "on"
    return False


class SamsungTVIPControlColorToneSelect(SelectEntity):
    """Select entity for the IP Control picture color tone."""

    _attr_has_entity_name = True
    _attr_icon = "mdi:palette-swatch"
    _attr_should_poll = True

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        host: str,
        device_name: str,
        device_unique_id: str,
    ) -> None:
        """Initialize the IP Control color tone select."""
        self.hass = hass
        self._entry_id = entry.entry_id
        self._host = host
        self._device_name = device_name
        self._device_unique_id = device_unique_id
        self._ip_control: SamsungIPControl | None = None
        self._ip_control_token: str | None = None
        self._attr_unique_id = f"{device_unique_id}_ip_control_color_tone"
        self._attr_translation_key = "ip_color_tone"
        self._attr_options = list(COLOR_TONE_OPTIONS)
        self._attr_current_option: str | None = None
        self._attr_available = False

    @property
    def device_info(self) -> DeviceInfo:
        """Link this entity to the TV device."""
        return DeviceInfo(
            identifiers={(DOMAIN, self._device_unique_id)},
            name=self._device_name,
        )

    @property
    def available(self) -> bool:
        """Available only while IP Control is paired, enabled, and reachable."""
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        return bool(entry and _ip_control_active(entry) and self._attr_available)

    def _device_title(self) -> str:
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        return entry.title if entry else (self._device_name or "this Samsung TV")

    def _get_ip_control(self) -> SamsungIPControl | None:
        """Return a live IP Control client if paired AND enabled."""
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        if entry is None or not _ip_control_active(entry):
            self._ip_control = None
            self._ip_control_token = None
            return None
        token = entry.data.get(CONF_IP_CONTROL_TOKEN)
        if self._ip_control is None or self._ip_control_token != token:
            self._ip_control = SamsungIPControl(
                self.hass,
                self._host,
                port=ip_control_port(entry.data),
                token=token,
            )
            self._ip_control_token = token
        return self._ip_control

    async def async_select_option(self, option: str) -> None:
        """Set picture color tone through IP Control."""
        if option not in COLOR_TONE_OPTIONS:
            raise HomeAssistantError(
                f"Color tone must be one of {', '.join(COLOR_TONE_OPTIONS)}."
            )

        client = self._get_ip_control()
        if client is None:
            raise HomeAssistantError(
                "IP Control is not paired or is disabled for this TV."
            )

        try:
            self._attr_current_option = await client.async_set_color_tone(option)
            self._attr_available = True
        except SamsungIPControlAuthError as ex:
            self._mark_unavailable()
            notify_token_problem(
                self.hass, self._entry_id, METHOD_IP_CONTROL, self._device_title()
            )
            raise HomeAssistantError(
                f"IP Control token rejected while setting color tone: {ex}"
            ) from ex
        except SamsungIPControlModeLockedError as ex:
            # Reversible TV-side state, not a pairing or capability problem —
            # leave the entity available so the next attempt (after switching
            # picture mode) can succeed without re-pairing.
            raise HomeAssistantError(
                f"Color tone can't be changed right now: {ex}"
            ) from ex
        except SamsungIPControlError as ex:
            self._mark_unavailable()
            raise HomeAssistantError(
                f"Failed to set color tone via IP Control: {ex}"
            ) from ex

        clear_token_problem(self.hass, self._entry_id, METHOD_IP_CONTROL)
        self.async_write_ha_state()

    async def async_update(self) -> None:
        """Read current picture color tone from IP Control."""
        # See _tv_normal_viewing: this entity polls on its own rather than
        # through IPControlVideoCoordinator, so without this gate it kept
        # reading a sleeping TV every 30 s at ~7.8 s a time — 4 392 core
        # warnings in 21 h on a 13-TV install (#248).
        if not _tv_normal_viewing(self.hass, self._entry_id):
            self._mark_unavailable()
            return

        client = self._get_ip_control()
        if client is None:
            self._mark_unavailable()
            return

        try:
            self._attr_current_option = await client.async_get_color_tone()
            self._attr_available = True
        except SamsungIPControlAuthError as ex:
            _LOGGER.warning(
                "IP Control color tone read for %s: token rejected (%s) — "
                "re-pair via the integration options",
                self._host,
                ex,
            )
            self._mark_unavailable()
            notify_token_problem(
                self.hass, self._entry_id, METHOD_IP_CONTROL, self._device_title()
            )
        except SamsungIPControlError as ex:
            _LOGGER.debug(
                "Could not refresh IP Control color tone for %s: %s", self._host, ex
            )
            self._mark_unavailable()
        else:
            clear_token_problem(self.hass, self._entry_id, METHOD_IP_CONTROL)

    def _mark_unavailable(self) -> None:
        """Expose no selected color tone until a live IP Control read succeeds."""
        self._attr_available = False
        self._attr_current_option = None


# ══════════════════════════════════════════════════════════════════════════
# IP Control Picture Mode
# ══════════════════════════════════════════════════════════════════════════


class _SharedIPSelect(SelectEntity):
    """Use shared status until the selector's normal read deadline."""

    _attr_should_poll = False
    _shared_field_name: str
    _shared_read_ready = False
    _shared_read_window: ReadDeadline | None = None
    _shared_coordinator = None
    _shared_unsub: Callable[[], None] | None = None
    _shared_refresh_task: asyncio.Task | None = None
    _last_direct_read_at: float | None = None
    _shared_removed = False
    _shared_write_revision = 0

    @property
    def should_poll(self) -> bool:
        return self.force_update

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._shared_removed = False
        self._bind_shared_reads()
        self._shared_snapshot_changed()

    async def async_will_remove_from_hass(self) -> None:
        self._shared_removed = True
        if self._shared_unsub is not None:
            self._shared_unsub()
            self._shared_unsub = None
        if self._shared_read_window is not None:
            self._shared_read_window.close()
            self._shared_read_window = None
        if self._shared_refresh_task is not None:
            self._shared_refresh_task.cancel()
            self._shared_refresh_task = None
        await super().async_will_remove_from_hass()

    def _bind_shared_reads(self) -> None:
        if not self.entity_id or self._shared_removed:
            return
        if self.force_update:
            # force_update needs HA's poller to publish unchanged values.
            self._attr_should_poll = True
            if self._shared_unsub is not None:
                self._shared_unsub()
                self._shared_unsub = None
            if self._shared_read_window is not None:
                self._shared_read_window.close()
                self._shared_read_window = None
            self._shared_coordinator = None
            return
        if self._shared_read_window is None:
            self._shared_read_window = ReadDeadline(
                SCAN_INTERVAL.total_seconds(), self._request_shared_fallback
            )
            self._shared_read_window.record(
                self._last_direct_read_at or time.monotonic()
            )
        coordinator = state_coordinator(self.hass, self._entry_id)
        if coordinator is self._shared_coordinator:
            return
        if self._shared_unsub is not None:
            self._shared_unsub()
            self._shared_unsub = None
        self._shared_coordinator = coordinator
        if coordinator is not None:
            self._shared_unsub = coordinator.async_add_listener(
                self._shared_snapshot_changed
            )

    def _normal_viewing(self) -> bool:
        return _tv_normal_viewing(self.hass, self._entry_id)

    def _visible_value(self) -> tuple:
        return (
            self._attr_current_option,
            self._attr_available,
            tuple(self._attr_options),
            getattr(self, "_tv_value", None),
        )

    @callback
    def _shared_snapshot_changed(self) -> None:
        if self._shared_removed:
            return
        self._bind_shared_reads()
        before = self._visible_value()
        if not self._normal_viewing():
            self._mark_unavailable()
        elif self._shared_read_ready:
            self._consume_shared_value()
        if before != self._visible_value():
            self.async_write_ha_state()

    def _shared_value(self) -> tuple[str, float] | None:
        if not self._shared_read_ready or self._shared_read_window is None:
            return None
        reading = shared_field(self._shared_coordinator, self._shared_field_name)
        if reading is None:
            return None
        value, observed_at = reading
        if (
            not isinstance(value, str)
            or not value.strip()
            or value.strip().casefold() in {"unknown", "unavailable", "none", "null"}
            or not self._shared_read_window.accepts(observed_at)
        ):
            return None
        return value, observed_at

    def _record_direct_result(self, revision: int | None = None) -> bool:
        window = self._shared_read_window
        if revision is not None and revision != self._shared_write_revision:
            return False
        self._last_direct_read_at = time.monotonic()
        if window is not None:
            window.record(self._last_direct_read_at)
        return True

    def _begin_shared_write(self) -> int:
        self._shared_write_revision += 1
        return self._shared_write_revision

    def _read_failed(self, revision: int) -> None:
        if revision == self._shared_write_revision:
            self._mark_unavailable()

    def _request_shared_fallback(self) -> None:
        if self._shared_removed:
            return
        if self._shared_refresh_task is None or self._shared_refresh_task.done():
            self._shared_refresh_task = self.hass.async_create_task(
                self._async_shared_fallback()
            )

    async def _async_shared_fallback(self) -> None:
        window = self._shared_read_window
        if window is None or window.current():
            return
        await self.async_update()
        if not self._shared_removed:
            self.async_write_ha_state()


class SamsungTVIPControlPictureModeSelect(_SharedIPSelect):
    """Select entity for the picture mode via IP Control ``pictureModeControl``.

    Local, cloud-free counterpart of :class:`SamsungTVPictureModeSelect`, for
    setups without SmartThings. The TV takes OCF names (``Movie``,
    ``FilmmakerMode``), the same in every menu language; the options are their
    snake-case keys (``movie``, ``filmmaker_mode``), translated by Home
    Assistant, so automations keep working whatever language the TV menu is
    in. A mode the TV reports that is not in the base list (``Natural`` on a
    model that has it) is learned and offered too. An HDR or PC variant
    (``StandardHDR``) is shown as its mode, with the raw value in the
    ``tv_picture_mode`` attribute. The method answers -32601 while art is on
    screen and on models without it: the entity is then unavailable.
    """

    _attr_has_entity_name = True
    _attr_translation_key = "picture_mode"
    _attr_icon = "mdi:television-ambient-light"
    _shared_field_name = "pictureMode"

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        host: str,
        device_name: str,
        device_unique_id: str,
        mobilebff: SamsungMobileBFF | None = None,
    ) -> None:
        """Initialize the IP Control picture mode select."""
        self.hass = hass
        self._mobilebff = mobilebff
        self._unsub_local: Callable[[], None] | None = None
        self._entry_id = entry.entry_id
        self._host = host
        self._device_name = device_name
        self._device_unique_id = device_unique_id
        self._ip_control: SamsungIPControl | None = None
        self._ip_control_token: str | None = None
        self._attr_unique_id = f"{device_unique_id}_ip_control_picture_mode"
        # Option key -> the OCF name the TV takes (and reported, when learned).
        self._ocf_by_option = {picture_mode_slug(v): v for v in PICTURE_MODE_OPTIONS}
        self._attr_options = list(self._ocf_by_option)
        self._attr_current_option: str | None = None
        # Last value the TV reported, variant included (e.g. StandardHDR).
        self._tv_value: str | None = None
        # The last generated (AI Customisation) code the TV took for content:
        # one it accepted on a set, or reported during stable playback. The
        # set falls back to it when the freshly-learned code is a stale
        # home-screen / app-switch id the TV refuses with -32002 (#397).
        self._last_usable_generated: str | None = None
        # Media-player source last seen, and when it last changed, so a
        # generated reading taken during an app switch is not trusted (#397).
        self._last_source: str | None = None
        self._source_changed_at: float = 0.0
        self._attr_available = False
        self._unsupported_logged = False

    @property
    def device_info(self) -> DeviceInfo:
        """Link this entity to the TV device."""
        return DeviceInfo(
            identifiers={(DOMAIN, self._device_unique_id)},
            name=self._device_name,
        )

    @property
    def available(self) -> bool:
        """Available only while IP Control is paired, enabled, and reachable."""
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        return bool(entry and _ip_control_active(entry) and self._attr_available)

    def _device_title(self) -> str:
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        return entry.title if entry else (self._device_name or "this Samsung TV")

    def _get_ip_control(self) -> SamsungIPControl | None:
        """Return a live IP Control client if paired AND enabled."""
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        if entry is None or not _ip_control_active(entry):
            self._ip_control = None
            self._ip_control_token = None
            return None
        token = entry.data.get(CONF_IP_CONTROL_TOKEN)
        if self._ip_control is None or self._ip_control_token != token:
            self._ip_control = SamsungIPControl(
                self.hass,
                self._host,
                port=ip_control_port(entry.data),
                token=token,
            )
            self._ip_control_token = token
        return self._ip_control

    @property
    def extra_state_attributes(self) -> dict[str, str] | None:
        """Expose the raw value the TV reported (HDR variant included)."""
        return {"tv_picture_mode": self._tv_value} if self._tv_value else None

    def _mp_source(self) -> str | None:
        """The source the media player reports for this TV, if any."""
        hass = getattr(self, "hass", None)
        if hass is None:
            return None
        try:
            registry = er.async_get(hass)
            for entity in registry.entities.get_entries_for_config_entry_id(
                self._entry_id
            ):
                if entity.domain != "media_player":
                    continue
                state = hass.states.get(entity.entity_id)
                return state.attributes.get("source") if state else None
        except (AttributeError, TypeError):
            return None
        return None

    def _apply_tv_value(self, value: str, *, from_set: bool = False) -> None:
        """Show what the TV reported, learning a mode not offered yet.

        ``from_set`` marks a value the TV just accepted on a set, so it is
        always a code good for the current content.
        """
        self._tv_value = value
        if picture_mode_ip_is_generated(value):
            # AI Customisation: one option for the whole generated family, and
            # the value behind it is refreshed every poll, because the TV takes
            # back only the id it is reporting for what is on screen (#352).
            option = PICTURE_MODE_GENERATED_OPTION
            ocf = value
            # Remember a generated code the TV took for content, so a later
            # set can fall back to it when the freshly-learned id is a stale
            # home-screen / app-switch one the TV refuses (#397). Trust a code
            # it just accepted on a set; from a poll, trust it only once the
            # media-player source has settled (an app switch reports an id the
            # TV never accepts for content).
            if from_set:
                self._last_usable_generated = value
            else:
                now = time.monotonic()
                source = self._mp_source()
                if source != self._last_source:
                    self._last_source = source
                    self._source_changed_at = now
                if now - self._source_changed_at >= _SOURCE_SETTLE_SECONDS:
                    self._last_usable_generated = value
        else:
            ocf = picture_mode_ip_base(value)
            option = picture_mode_slug(ocf)
        if option not in self._ocf_by_option:
            self._attr_options = [*self._attr_options, option]
        elif option not in self._attr_options:
            self._attr_options = [*self._attr_options, option]
        self._ocf_by_option[option] = ocf
        self._attr_current_option = option

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self._mobilebff is not None:
            self._unsub_local = self._mobilebff.add_listener(self._local_changed)
            self._apply_local_modes()

    async def async_will_remove_from_hass(self) -> None:
        if self._unsub_local is not None:
            self._unsub_local()
            self._unsub_local = None
        await super().async_will_remove_from_hass()

    @callback
    def _local_changed(self) -> None:
        """The TV pushed the picture modes its current input offers."""
        if self._apply_local_modes() and self.platform is not None:
            self.async_write_ha_state()

    def _apply_local_modes(self) -> bool:
        """Offer the modes the TV lists for the current input.

        pictureModeControl cannot list modes, so without this the select
        offers a fixed set and the TV refuses (-32002) a mode the current
        input lacks — FILMMAKER MODE on HDMI on a Frame 2024. The quick
        settings list is per input and pushed on an input switch. The current
        option stays offered even if the list omits it (an AI Mode value).
        """
        layer = self._mobilebff.picture_modes if self._mobilebff else None
        if layer is None:
            return False
        options: list[str] = []
        for mode_id, _label in layer.modes:
            ocf = picture_mode_ocf(mode_id)
            option = picture_mode_slug(ocf)
            self._ocf_by_option.setdefault(option, ocf)
            if option not in options:
                options.append(option)
        current = self._attr_current_option
        if current is not None and current not in options:
            options.append(current)
        if options == self._attr_options:
            return False
        self._attr_options = options
        return True

    async def async_select_option(self, option: str) -> None:
        """Set the picture mode through IP Control."""
        client = self._get_ip_control()
        if client is None:
            raise HomeAssistantError(
                "IP Control is not paired or is disabled for this TV."
            )

        value = self._ocf_by_option.get(option) or picture_mode_ip_value(option)
        if not value:
            raise HomeAssistantError(f"Unknown picture mode '{option}'.")
        revision = self._begin_shared_write()
        if option == PICTURE_MODE_GENERATED_OPTION:
            # AI Customisation takes only the generated id the TV reports for
            # what is on screen, and a switch/home-screen reading is one it
            # never accepts for content. Send the freshly-learned id, but fall
            # back to the last one that played, so a set during video survives
            # a stale reading (#397). A Gen_ code has no HDR variant.
            primary = value
            fallback = (
                self._last_usable_generated
                if self._last_usable_generated and self._last_usable_generated != value
                else None
            )
        else:
            variant = picture_mode_ip_variant(value, self._tv_value)
            if variant:
                # While HDR plays the TV reports e.g. StandardHDR and takes
                # only that name for a standard mode — the plain name answers
                # -32002 and flashes "function not available" on screen (#400).
                # Send the suffixed variant first, the plain name as fallback.
                primary, fallback = variant, value
            else:
                primary, fallback = value, variant
        try:
            applied = await client.async_set_picture_mode(primary, fallback)
        except SamsungIPControlAuthError as ex:
            self._mark_unavailable()
            notify_token_problem(
                self.hass, self._entry_id, METHOD_IP_CONTROL, self._device_title()
            )
            raise HomeAssistantError(
                f"IP Control token rejected while setting picture mode: {ex}"
            ) from ex
        except SamsungIPControlUnsupportedError as ex:
            raise HomeAssistantError(
                f"This TV does not offer picture mode over IP Control: {ex}"
            ) from ex
        except SamsungIPControlError as ex:
            # -32002 here is the TV refusing the NAME (e.g. a mode the current
            # input does not offer), not a transport fault: keep the entity
            # available so another choice can be made right away.
            if option == PICTURE_MODE_GENERATED_OPTION:
                sent = primary if not fallback else f"{primary}, then {fallback}"
                raise HomeAssistantError(
                    f"The TV refused picture mode '{option}' ({ex}). It takes "
                    "only the code it is reporting for what is on screen right "
                    f"then; the code sent was {sent}. Turn AI Customisation on "
                    "from the TV's own AI Mode settings instead."
                ) from ex
            raise HomeAssistantError(
                f"The TV refused picture mode '{option}': {ex}"
            ) from ex

        if self._record_direct_result(revision):
            self._apply_tv_value(applied, from_set=True)
            self._attr_available = True
        # The per-mode picture numbers can start their settle time now: waiting
        # for the shared state poll to notice would add up to its interval. (A
        # switch made with the remote is only ever seen by that poll.)
        settle = (
            self.hass.data.get(DOMAIN, {})
            .get(self._entry_id, {})
            .get(DATA_PICTURE_MODE_SETTLE)
        )
        if settle is not None:
            settle.switched(applied)
        clear_token_problem(self.hass, self._entry_id, METHOD_IP_CONTROL)
        self.async_write_ha_state()

    async def async_update(self) -> None:
        """Read the current picture mode from IP Control."""
        self._bind_shared_reads()
        # Same gate as the color tone select: no polling of a TV that is off
        # or showing art, where the method answers -32601 or times out (#248).
        if not _tv_normal_viewing(self.hass, self._entry_id):
            self._mark_unavailable()
            return

        client = self._get_ip_control()
        if client is None:
            self._mark_unavailable()
            return

        revision = self._shared_write_revision
        try:
            current = await client.async_get_picture_mode()
        except SamsungIPControlAuthError as ex:
            _LOGGER.warning(
                "IP Control picture mode read for %s: token rejected (%s) — "
                "re-pair via the integration options",
                self._host,
                ex,
            )
            self._read_failed(revision)
            notify_token_problem(
                self.hass, self._entry_id, METHOD_IP_CONTROL, self._device_title()
            )
            return
        except SamsungIPControlUnsupportedError as ex:
            if not self._unsupported_logged:
                _LOGGER.info(
                    "%s does not answer pictureMode over IP Control (%s); the "
                    "Picture Mode select stays unavailable on this model",
                    self._host,
                    ex,
                )
                self._unsupported_logged = True
            self._read_failed(revision)
            return
        except SamsungIPControlError as ex:
            _LOGGER.debug(
                "Could not refresh IP Control picture mode for %s: %s",
                self._host,
                ex,
            )
            self._read_failed(revision)
            return

        self._shared_read_ready = True
        if self._record_direct_result(revision):
            self._apply_tv_value(current)
            self._attr_available = True
        clear_token_problem(self.hass, self._entry_id, METHOD_IP_CONTROL)

    def _consume_shared_value(self) -> bool:
        reading = self._shared_value()
        if reading is None or reading[0] == "Ambient":
            return False
        self._apply_tv_value(reading[0])
        self._attr_available = True
        self._shared_read_window.record(reading[1])
        return True

    def _mark_unavailable(self) -> None:
        """Expose no selected mode until a live IP Control read succeeds."""
        self._attr_available = False
        self._attr_current_option = None
        self._record_direct_result()


# ══════════════════════════════════════════════════════════════════════════
# Speaker output select — IP Control primary, SmartThings fallback
# ══════════════════════════════════════════════════════════════════════════

# speakerSelectControl public targets that are directly selectable (verified on
# Frame 2024/2025). "External" is only ever REPORTED by the getter; selecting a
# specific external device goes through externalSpeakerControl with the
# name/id discovered from its getter.
_SPEAKER_BASE_OPTIONS = ("Internal", "AudioOut/Optical")


class _OutputSetFromHA(NamedTuple):
    """A device selected from HA, and what the channel named just before."""

    named_before: str  # the output name the channel gave before the switch
    device: str  # the device switched to


class SamsungTVIPControlSpeakerSelect(_SharedIPSelect):
    """Speaker output select via IP Control (local).

    Options are the two fixed public targets plus every external audio device
    the TV currently lists (e.g. an HDMI-eARC receiver) — discovered live via
    ``externalSpeakerControl``, so the receiver only appears while reachable.
    This is richer than SmartThings, whose app only offers internal/optical.

    With several devices listed, "External" does not say which one is in use.
    A 2023 S90C (QE65S90C, 23_PTM_QD_T09) with a soundbar on HDMI-eARC lists
    three (Q-Symphony, Q-Series Soundbar(HDMI-eARC), Soundbar (Wi-Fi)) and
    answers "External" on speakerSelectControl and getTVStates alike, so the
    state was unknown. Its quick-settings channel names the output in use by
    the same name as the device list, and that name resolves "External".
    """

    _attr_has_entity_name = True
    _attr_icon = "mdi:speaker"
    _shared_field_name = "speakerSelect"
    _output_refresh_lock: asyncio.Lock | None = None
    _speaker_discovery_ready = False
    _quick_settings: SamsungMobileBFF | None = None
    _quick_settings_unsub: Callable[[], None] | None = None
    # The output name the quick-settings channel last gave this entity.
    _quick_output_seen: str | None = None
    # A device selected from HA stands until the channel names something else,
    # or until a read of the channel made after the switch has answered.
    _output_set_from_ha: _OutputSetFromHA | None = None
    # Counts the switches made from HA, so a read can tell it began after one.
    _output_set_count = 0

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        host: str,
        device_name: str,
        device_unique_id: str,
    ) -> None:
        """Initialize the IP Control speaker output select."""
        self.hass = hass
        self._entry_id = entry.entry_id
        self._host = host
        self._device_name = device_name
        self._device_unique_id = device_unique_id
        self._ip_control: SamsungIPControl | None = None
        self._ip_control_token: str | None = None
        self._attr_unique_id = f"{device_unique_id}_ip_control_speaker_select"
        self._attr_translation_key = "speaker_select"
        self._attr_options = list(_SPEAKER_BASE_OPTIONS)
        self._attr_current_option: str | None = None
        self._attr_available = False
        # deviceName -> deviceId of the external speakers currently listed.
        self._external_devices: dict[str, str] = {}

    @property
    def device_info(self) -> DeviceInfo:
        """Link this entity to the TV device."""
        return DeviceInfo(
            identifiers={(DOMAIN, self._device_unique_id)},
            name=self._device_name,
        )

    @property
    def available(self) -> bool:
        """Available only while IP Control is paired, enabled, and reachable."""
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        return bool(entry and _ip_control_active(entry) and self._attr_available)

    def _device_title(self) -> str:
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        return entry.title if entry else (self._device_name or "this Samsung TV")

    def _get_ip_control(self) -> SamsungIPControl | None:
        """Return a live IP Control client if paired AND enabled."""
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        if entry is None or not _ip_control_active(entry):
            self._ip_control = None
            self._ip_control_token = None
            return None
        token = entry.data.get(CONF_IP_CONTROL_TOKEN)
        if self._ip_control is None or self._ip_control_token != token:
            self._ip_control = SamsungIPControl(
                self.hass,
                self._host,
                port=ip_control_port(entry.data),
                token=token,
            )
            self._ip_control_token = token
        return self._ip_control

    def _tv_normal_viewing(self) -> bool:
        """True when the TV is on for normal viewing (not off, not Art Mode).

        The speaker methods answer -32601 while the panel displays Art (same
        firmware ambiguity as the picture calibration methods), so only poll —
        and only allow switching — during normal viewing. Field-observed: 50
        pointless -32601 reads per art session before this gate.
        """
        return _tv_normal_viewing(self.hass, self._entry_id)

    def _rebuild_options(self) -> None:
        """Options = fixed public targets + currently listed external devices."""
        options = list(_SPEAKER_BASE_OPTIONS)
        options.extend(self._external_devices)
        # Keep a plain "External" entry only when the TV reports External but
        # no device is listed (so the current option always exists in options).
        if self._attr_current_option == "External" and not self._external_devices:
            options.append("External")
        self._attr_options = options

    async def async_select_option(self, option: str) -> None:
        """Switch the speaker output through IP Control."""
        # Guardrail: the speaker methods answer -32601 while the TV is off or
        # displaying Art — don't even hit the TV, give a clear message.
        if not self._tv_normal_viewing():
            raise HomeAssistantError(
                "Cannot change the speaker output: the TV must be on and out "
                "of Art Mode."
            )
        client = self._get_ip_control()
        if client is None:
            raise HomeAssistantError(
                "IP Control is not paired or is disabled for this TV."
            )

        try:
            if option in self._external_devices:
                named_before = self._quick_output_name()
                revision = self._begin_shared_write()
                await client.async_set_external_speaker(
                    option, self._external_devices[option]
                )
                self._output_set_from_ha = None
                if (
                    named_before is not None
                    and named_before != option
                    and self._quick_output_name() == named_before
                ):
                    self._output_set_from_ha = _OutputSetFromHA(named_before, option)
                self._output_set_count += 1
            elif option in _SPEAKER_BASE_OPTIONS:
                revision = self._begin_shared_write()
                await client.async_set_speaker_select(option)
                self._output_set_from_ha = None
                self._output_set_count += 1
            else:
                # The bare "External" placeholder (device list empty) — there
                # is no target to switch to.
                raise HomeAssistantError(
                    "No external audio device is currently available — turn "
                    "the receiver/soundbar on and try again."
                )
            if self._record_direct_result(revision):
                self._attr_current_option = option
                self._attr_available = True
                self._last_speaker_raw = option
        except SamsungIPControlAuthError as ex:
            self._mark_unavailable()
            notify_token_problem(
                self.hass, self._entry_id, METHOD_IP_CONTROL, self._device_title()
            )
            raise HomeAssistantError(
                f"IP Control token rejected while setting speaker output: {ex}"
            ) from ex
        except SamsungIPControlModeLockedError as ex:
            # Reversible TV-side condition (e.g. the external device just went
            # away) — keep the entity available for the next attempt.
            raise HomeAssistantError(
                f"Speaker output can't be changed right now: {ex}"
            ) from ex
        except SamsungIPControlError as ex:
            raise HomeAssistantError(
                f"Failed to set speaker output via IP Control: {ex}"
            ) from ex

        clear_token_problem(self.hass, self._entry_id, METHOD_IP_CONTROL)
        self.async_write_ha_state()

    async def async_update(self) -> None:
        """Fetch fresh status for manual or forced updates."""
        await self._refresh_output(force_getter=True, discover=True)

    async def _refresh_output(self, *, force_getter: bool, discover: bool) -> None:
        if self._output_refresh_lock is None:
            self._output_refresh_lock = asyncio.Lock()
        async with self._output_refresh_lock:
            await self._read_output(force_getter=force_getter, discover=discover)

    async def _read_output(self, *, force_getter: bool, discover: bool) -> None:
        self._bind_shared_reads()
        self._bind_quick_settings()
        if not self._tv_normal_viewing():
            self._mark_unavailable()
            return
        client = self._get_ip_control()
        if client is None:
            self._mark_unavailable()
            return

        read_at = time.monotonic()
        revision = self._shared_write_revision
        direct_read = False
        try:
            reading = self._shared_value() if not force_getter else None
            if reading is not None and self._shared_output_usable(reading[0]):
                current, observed_at = reading
            elif (
                not force_getter
                and self._shared_read_window is not None
                and self._shared_read_window.current()
                and getattr(self, "_last_speaker_raw", None) is not None
            ):
                current = self._last_speaker_raw
                observed_at = self._shared_read_window.observed_at
            else:
                current = await client.async_get_speaker_select()
                observed_at = read_at
                direct_read = True
            if discover:
                self._external_devices = {
                    dev["deviceName"]: dev["deviceId"]
                    for dev in await client.async_get_external_speakers()
                }
                self._speaker_discovery_ready = True
                # Discovery can now resolve device IDs in the latest shared status.
                updated = self._shared_value() if not force_getter else None
                if updated is not None and self._shared_output_usable(updated[0]):
                    current, observed_at = updated
                    direct_read = False
        except SamsungIPControlAuthError as ex:
            _LOGGER.warning(
                "IP Control speaker read for %s: token rejected (%s) — "
                "re-pair via the integration options",
                self._host,
                ex,
            )
            self._read_failed(revision)
            notify_token_problem(
                self.hass, self._entry_id, METHOD_IP_CONTROL, self._device_title()
            )
            return
        except SamsungIPControlError as ex:
            _LOGGER.debug(
                "Could not refresh IP Control speaker output for %s: %s",
                self._host,
                ex,
            )
            self._read_failed(revision)
            return

        self._shared_read_ready = True
        window = self._shared_read_window
        if direct_read:
            accepted = self._record_direct_result(revision)
        else:
            accepted = window is not None and window.accepts(observed_at)
            if accepted:
                window.record(observed_at)
        if accepted:
            self._apply_speaker_value(current)
        self._rebuild_options()
        clear_token_problem(self.hass, self._entry_id, METHOD_IP_CONTROL)

    _discovery_unsub: Callable[[], None] | None = None
    _discovery_task: asyncio.Task | None = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._bind_quick_settings()
        if not self.force_update:
            self._discovery_unsub = async_track_time_interval(
                self.hass, self._request_discovery, SCAN_INTERVAL
            )

    async def async_will_remove_from_hass(self) -> None:
        if self._quick_settings_unsub is not None:
            self._quick_settings_unsub()
            self._quick_settings_unsub = None
        self._quick_settings = None
        if self._discovery_unsub is not None:
            self._discovery_unsub()
            self._discovery_unsub = None
        if self._discovery_task is not None:
            self._discovery_task.cancel()
            self._discovery_task = None
        await super().async_will_remove_from_hass()

    def _normal_viewing(self) -> bool:
        return self._tv_normal_viewing()

    @callback
    def _request_discovery(self, _now=None) -> None:
        if self._shared_removed:
            return
        if self._discovery_task is None or self._discovery_task.done():
            self._discovery_task = self.hass.async_create_task(self._async_discover())

    def _output_needs_the_channel(self) -> bool:
        """True while the output in use is a device only the channel can name."""
        return (
            len(self._external_devices) > 1
            and self._attr_current_option not in _SPEAKER_BASE_OPTIONS
        )

    async def _read_quick_output(self) -> None:
        """Read the output's name from the channel, in case it was not pushed.

        A fresh read also ends the hold of a switch made from HA, unless
        another switch was made while the read was on the wire.
        """
        client = self._quick_settings_client()
        if client is None or not client.connected:
            return
        if not self._output_needs_the_channel() or not self._normal_viewing():
            return
        switches = self._output_set_count
        if not await client.async_read_settings():
            return
        if self._output_set_count == switches:
            self._output_set_from_ha = None
        self._quick_output_seen = self._quick_output_name()
        self._follow_channel()

    async def _async_discover(self) -> None:
        before = self._visible_value()
        await self._refresh_output(force_getter=False, discover=True)
        await self._read_quick_output()
        if not self._shared_removed and before != self._visible_value():
            self.async_write_ha_state()

    async def _async_shared_fallback(self) -> None:
        window = self._shared_read_window
        if window is None or window.current():
            return
        await self._refresh_output(force_getter=False, discover=False)
        if not self._shared_removed:
            self.async_write_ha_state()

    def _quick_settings_client(self) -> SamsungMobileBFF | None:
        """The entry's quick-settings channel, created after this entity."""
        data = getattr(self.hass, "data", None)
        entry_data = data.get(DOMAIN, {}).get(self._entry_id) if data else None
        if not isinstance(entry_data, dict):
            return None
        return entry_data.get(DATA_MOBILEBFF)

    def _bind_quick_settings(self) -> None:
        """Listen to the quick-settings channel once it and the entity exist."""
        if not self.entity_id or self._shared_removed:
            return
        client = self._quick_settings_client()
        if client is self._quick_settings:
            return
        if self._quick_settings_unsub is not None:
            self._quick_settings_unsub()
            self._quick_settings_unsub = None
        self._quick_settings = client
        self._output_set_from_ha = None
        if client is not None:
            self._quick_output_seen = client.sound_output
            self._quick_settings_unsub = client.add_listener(
                self._quick_settings_changed
            )

    def _quick_output_name(self) -> str | None:
        client = self._quick_settings_client()
        return client.sound_output if client is not None else None

    def _named_external_device(self) -> str | None:
        """The listed device the quick-settings channel names as in use.

        None when the channel is absent, or names something that is not a
        listed device (the TV speaker, in the menu language): "External" then
        stays as unresolved as it was.
        """
        name = self._quick_output_name()
        pending = self._output_set_from_ha
        if pending is not None and name == pending.named_before:
            # The channel has not followed a switch made from here yet.
            name = pending.device
        return name if name in self._external_devices else None

    @callback
    def _quick_settings_changed(self) -> None:
        """The quick-settings channel reported a change (of any setting)."""
        if self._shared_removed:
            return
        name = self._quick_output_name()
        if name == self._quick_output_seen:
            return
        self._quick_output_seen = name
        pending = self._output_set_from_ha
        if pending is not None and name != pending.named_before:
            self._output_set_from_ha = None
        self._follow_channel()

    def _follow_channel(self) -> None:
        """Show the output the channel names, when the select can resolve it."""
        if not self._attr_available or not self._normal_viewing():
            return
        before = self._visible_value()
        if (name := self._named_external_device()) is not None:
            # Measured on a Frame 2024 for other settings: pushed within a
            # second of the change, ahead of the status poll. Not measured for
            # the sound output on the S90C (QE65S90C, 23_PTM_QD_T09), which is
            # why discovery also reads the channel again.
            self._apply_speaker_value(name)
        elif (raw := getattr(self, "_last_speaker_raw", None)) is not None:
            self._apply_speaker_value(raw)
        if before != self._visible_value() and self.entity_id:
            self.async_write_ha_state()

    def _shared_output_usable(self, value: str) -> bool:
        current = resolve_speaker_select_option(value, self._external_devices)
        return (
            current in _SPEAKER_BASE_OPTIONS
            or current in self._external_devices
            or (
                current == "External"
                and (
                    len(self._external_devices) <= 1
                    or self._named_external_device() is not None
                )
            )
        )

    def _apply_speaker_value(self, value: str) -> None:
        self._last_speaker_raw = value
        current = resolve_speaker_select_option(value, self._external_devices)
        if current == "External" and not self._speaker_discovery_ready:
            # Wait for discovery before publishing the generic External option.
            self._attr_current_option = None
            self._attr_available = False
            return
        if current == "External" and len(self._external_devices) == 1:
            current = next(iter(self._external_devices))
        elif current == "External":
            current = self._named_external_device() or current
        self._attr_current_option = current
        self._attr_available = True
        self._rebuild_options()

    def _consume_shared_value(self) -> bool:
        reading = self._shared_value()
        if reading is None or not self._shared_output_usable(reading[0]):
            return False
        self._apply_speaker_value(reading[0])
        self._shared_read_window.record(reading[1])
        return True

    def _mark_unavailable(self) -> None:
        """Expose no speaker output until a live IP Control read succeeds."""
        self._attr_available = False
        self._attr_current_option = None
        self._record_direct_result()


class SamsungTVSTMediaOutputSelect(SelectEntity):
    """Speaker output select via SmartThings ``samsungvd.mediaOutput``.

    Cloud fallback for TVs without IP Control paired. Options/current value
    come from the capability's ``supportedOutputList`` / ``currentOutput``
    attributes (the TV populates them on demand — the entity stays unavailable
    until they appear); switching sends the ``setOutput`` command.
    """

    _attr_has_entity_name = True
    _attr_icon = "mdi:speaker"
    _attr_should_poll = True

    _CAPABILITY = "samsungvd.mediaOutput"

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        device_name: str,
        device_unique_id: str,
        api_key: str,
        device_id: str,
        session,
    ) -> None:
        """Initialize the SmartThings media output select."""
        self.hass = hass
        self._entry = entry
        self._device_name = device_name
        self._device_unique_id = device_unique_id
        self._api_key = api_key
        self._device_id = device_id
        self._session = session
        self._attr_unique_id = f"{device_unique_id}_st_media_output"
        self._attr_translation_key = "speaker_select"
        self._attr_options: list[str] = []
        self._attr_current_option: str | None = None
        # Cooldown: skip polls briefly after a change (cloud lags behind).
        self._skip_poll_until: float = 0

    @property
    def device_info(self) -> DeviceInfo:
        """Link this entity to the TV device."""
        return DeviceInfo(
            identifiers={(DOMAIN, self._device_unique_id)},
            name=self._device_name,
        )

    @property
    def available(self) -> bool:
        """Only available once the TV has populated the output list."""
        return len(self._attr_options) > 0

    def _get_api_key(self) -> str:
        """Get current API key, refreshing from entry data for OAuth."""
        entry = self.hass.config_entries.async_get_entry(self._entry.entry_id)
        if entry:
            oauth_token = entry.data.get(CONF_OAUTH_TOKEN)
            if isinstance(oauth_token, dict):
                new_key = oauth_token.get("access_token")
                if new_key:
                    self._api_key = new_key
                    return new_key
            api_key = entry.data.get(CONF_API_KEY)
            if api_key:
                self._api_key = api_key
        return self._api_key

    def _tv_powered_off(self) -> bool:
        """True when the linked TV is off (not showing Art) — skip ST poll."""
        registry = er.async_get(self.hass)
        for entity in registry.entities.get_entries_for_config_entry_id(
            self._entry.entry_id
        ):
            if entity.domain != "media_player":
                continue
            state = self.hass.states.get(entity.entity_id)
            if state is None:
                return False
            if state.state not in (STATE_OFF, "unavailable"):
                return False
            return state.attributes.get("art_mode_status") != "on"
        return False

    async def async_update(self) -> None:
        """Poll current output + supported list from SmartThings."""
        if time.time() < self._skip_poll_until:
            return
        if self._tv_powered_off():
            return
        url = (
            f"{_API_DEVICES}/{self._device_id}"
            f"/components/main/capabilities/{self._CAPABILITY}/status"
        )
        try:
            async with shared_json_get(
                self._session,
                url,
                headers={
                    "Authorization": f"Bearer {self._get_api_key()}",
                    "Accept": "application/json",
                },
            ) as resp:
                if resp.status != 200:
                    return
                data = await resp.json()
        except Exception as ex:  # pylint: disable=broad-except
            _LOGGER.debug("Error fetching media output status: %s", ex)
            return

        supported = data.get("supportedOutputList", {}).get("value")
        if isinstance(supported, list) and supported:
            self._attr_options = [str(item) for item in supported]
        current = data.get("currentOutput", {}).get("value")
        if current:
            self._attr_current_option = str(current)

    async def async_select_option(self, option: str) -> None:
        """Switch the speaker output through SmartThings setOutput."""
        url = f"{_API_DEVICES}/{self._device_id}/commands"
        body = {
            "commands": [
                {
                    "component": "main",
                    "capability": self._CAPABILITY,
                    "command": "setOutput",
                    "arguments": [option],
                }
            ]
        }
        try:
            async with self._session.post(
                url,
                json=body,
                headers={
                    "Authorization": f"Bearer {self._get_api_key()}",
                    "Accept": "application/json",
                },
            ) as resp:
                if resp.status != 200:
                    raise HomeAssistantError(
                        f"SmartThings rejected setOutput (status {resp.status})."
                    )
        except HomeAssistantError:
            raise
        except Exception as ex:  # pylint: disable=broad-except
            raise HomeAssistantError(
                f"Failed to set speaker output via SmartThings: {ex}"
            ) from ex
        # Optimistic + short poll cooldown: the cloud lags behind the panel.
        self._attr_current_option = option
        self._skip_poll_until = time.time() + 10
        self.async_write_ha_state()


# ══════════════════════════════════════════════════════════════════════════
# Matte select entities (Frame TV only)
# ══════════════════════════════════════════════════════════════════════════


class SamsungTVMatteSelectBase(SelectEntity):
    """Base class for Samsung Frame TV matte select entities."""

    _cache: ArtSelectCache | None = None
    _cache_key = ""  # overridden by subclass

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        art_api: SamsungTVAsyncArt,
        device_name: str,
        device_unique_id: str,
        cache: ArtSelectCache | None = None,
    ) -> None:
        self.hass = hass
        self._entry = entry
        self._art_api = art_api
        self._device_name = device_name
        self._device_unique_id = device_unique_id
        # Unknown until the TV or the cache says: showing a matte nobody read
        # invites an automation to apply it.
        self._attr_options: list[str] = []
        self._attr_current_option: str | None = None
        self._cache = cache
        if cache and (kept := cache.get(self._cache_key)) is not None:
            self._attr_options, self._attr_current_option = kept
        # (matte_id, monotonic time) of the matte this select just applied.
        self._pending_matte: tuple[str, float] | None = None
        # Poll (default 30s): async_update reads the Frame Art sensor's
        # already-published current_matte_id — no extra TV traffic — so a matte
        # changed on the TV or through the sibling select syncs by itself.
        self._attr_should_poll = True

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self._device_unique_id)},
            name=self._device_name,
        )

    def set_options(self, options: list[str]) -> None:
        """Update available options and refresh HA state."""
        self._attr_options = options
        if self._attr_current_option not in options:
            self._attr_current_option = None
        if self.platform is not None:
            self.async_write_ha_state()

    def _remember(self) -> None:
        """Keep the options and the matte the TV reported or accepted."""
        if self._cache is not None:
            self._cache.remember(
                self._cache_key, self._attr_options, self._attr_current_option
            )

    async def async_refresh_current(self) -> None:
        """Read current artwork matte from TV and update state."""
        try:
            async with asyncio.timeout(5):
                current = await self._art_api.get_current()
            if current:
                matte_id: str = current.get("matte_id", "")
                self._parse_matte_id(matte_id)
                self._remember()
                self.async_write_ha_state()
        except Exception as ex:
            _LOGGER.debug("Could not refresh current matte: %s", ex)

    async def async_update(self) -> None:
        """Sync from the Frame Art sensor's published matte (no TV call).

        The Frame Art coordinator already polls get_current_artwork every few
        seconds and publishes ``current_matte_id`` on its sensor; reading that
        state keeps both matte selects in step with TV-side changes without
        issuing any extra request.
        """
        state = self._frame_art_sensor_state()
        if state is None or state.state in ("unavailable", "unknown"):
            return
        matte_id = state.attributes.get("current_matte_id")
        if isinstance(matte_id, str) and matte_id:
            if self._sensor_behind_pending(matte_id):
                return
            self._parse_matte_id(matte_id)
            self._remember()

    def _sensor_behind_pending(self, matte_id: str) -> bool:
        """True while the sensor still shows the matte from before our change."""
        if self._pending_matte is None:
            return False
        pending, since = self._pending_matte
        if (
            matte_id.lower() == pending
            or time.monotonic() - since > MATTE_PENDING_GRACE
        ):
            self._pending_matte = None
            return False
        return True

    async def _async_apply_option(
        self, option: str, content_id: str, new_matte_id: str
    ) -> None:
        """Show the choice at once, apply it, and roll back if the TV fails."""
        previous = self._attr_current_option
        self._attr_current_option = option
        self.async_write_ha_state()
        try:
            await self._apply_matte(content_id, new_matte_id)
        except Exception:
            self._attr_current_option = previous
            self.async_write_ha_state()
            raise
        self._pending_matte = (new_matte_id.lower(), time.monotonic())
        self._remember()

    def _frame_art_sensor_state(self):
        """Return the Frame Art sensor's HA state object, or None."""
        registry = er.async_get(self.hass)
        sensor_id = registry.async_get_entity_id(
            "sensor", DOMAIN, f"{self._entry.entry_id}_frame_art"
        )
        return self.hass.states.get(sensor_id) if sensor_id else None

    def _art_is_displaying(self) -> bool:
        """True when the panel is actively displaying Art Mode.

        The art WebSocket's own cache can be None (invalidated); the Frame Art
        sensor's state layers every source (IP Control, WS, SmartThings), so
        trust either signal saying "on".
        """
        if self._art_api.art_mode:
            return True
        state = self._frame_art_sensor_state()
        return bool(state and state.state == "on")

    async def _apply_matte(self, content_id: str, new_matte_id: str) -> None:
        """Send the matte to the TV and force the panel to redisplay it.

        ``change_matte`` alone updates the stored matte but (on 2024 Frames at
        least) the panel keeps showing the old frame until the artwork is
        re-selected — so when Art Mode is actively displaying, re-select the
        same content with ``show=True`` after a short settle delay. When art
        is NOT being displayed, skip the re-select: ``show=True`` could wake
        the panel into Art Mode as a side effect.
        """
        await self._art_api.change_matte(content_id=content_id, matte_id=new_matte_id)
        if self._art_is_displaying():
            await asyncio.sleep(1)
            await self._art_api.select_image(content_id, show=True)

    def _parse_matte_id(self, matte_id: str) -> None:
        """To be implemented by subclass."""
        raise NotImplementedError


class SamsungTVMatteTypeSelect(SamsungTVMatteSelectBase):
    """Select entity for matte frame type (e.g. modern, shadowbox, triptych...)."""

    _attr_icon = "mdi:border-style"
    _attr_has_entity_name = True

    _cache_key = "matte_type"

    def __init__(self, hass, entry, art_api, device_name, device_unique_id, cache=None):
        super().__init__(hass, entry, art_api, device_name, device_unique_id, cache)
        self._attr_unique_id = f"{device_unique_id}_matte_type"
        self._attr_translation_key = "matte_type"

    def _parse_matte_id(self, matte_id: str) -> None:
        """Extract type part from matte_id (format: type_color or just type)."""
        if "_" in matte_id:
            matte_type = matte_id.rsplit("_", 1)[0]
        else:
            matte_type = matte_id or "none"
        # The TV reports some matte_ids upper-cased (e.g. SHADOWBOX_POLAR) while
        # the option list is lower-cased; match case-insensitively.
        matte_type = matte_type.lower()
        if matte_type in self._attr_options:
            self._attr_current_option = matte_type

    async def async_select_option(self, option: str) -> None:
        """Called when user picks a new matte type."""
        try:
            current = await self._art_api.get_current()
            if not current:
                raise HomeAssistantError(
                    "Cannot change the matte: no current artwork (is the TV on?)."
                )

            content_id: str = current.get("content_id", "")
            # The TV may report the matte upper-cased (SHADOWBOX_POLAR);
            # normalize so the composed id is always lower-case.
            existing_matte: str = (current.get("matte_id") or "none_polar").lower()

            if "_" in existing_matte:
                color_part = existing_matte.rsplit("_", 1)[1]
            else:
                color_part = "polar"

            new_matte_id = f"{option}_{color_part}" if option != "none" else "none"

            await self._async_apply_option(option, content_id, new_matte_id)
            _LOGGER.debug(
                "Matte type changed to %s (full id: %s)", option, new_matte_id
            )
        except HomeAssistantError:
            raise
        except Exception as ex:
            raise HomeAssistantError(f"Error changing matte type: {ex}") from ex


class SamsungTVMatteColorSelect(SamsungTVMatteSelectBase):
    """Select entity for matte color (e.g. polar, black, apricot...)."""

    _attr_icon = "mdi:palette"
    _attr_has_entity_name = True

    _cache_key = "matte_color"

    def __init__(self, hass, entry, art_api, device_name, device_unique_id, cache=None):
        super().__init__(hass, entry, art_api, device_name, device_unique_id, cache)
        self._attr_unique_id = f"{device_unique_id}_matte_color"
        self._attr_translation_key = "matte_color"

    def _parse_matte_id(self, matte_id: str) -> None:
        """Extract color part from matte_id (format: type_color)."""
        if "_" in matte_id:
            # Match case-insensitively: the TV may report e.g. SHADOWBOX_POLAR
            # while the option list is lower-cased.
            color = matte_id.rsplit("_", 1)[1].lower()
            if color in self._attr_options:
                self._attr_current_option = color

    async def async_select_option(self, option: str) -> None:
        """Called when user picks a new matte color."""
        try:
            current = await self._art_api.get_current()
            if not current:
                raise HomeAssistantError(
                    "Cannot change the matte: no current artwork (is the TV on?)."
                )

            content_id: str = current.get("content_id", "")
            existing_matte: str = (current.get("matte_id") or "none").lower()

            if "_" in existing_matte:
                type_part = existing_matte.rsplit("_", 1)[0]
            else:
                type_part = existing_matte

            if type_part in ("", "none"):
                # A color without a frame is meaningless: "none_<color>" is not
                # a valid matte id. Tell the user instead of sending garbage.
                raise HomeAssistantError(
                    "Select a matte type first — the color only applies when a "
                    "frame (matte type) is set."
                )

            new_matte_id = f"{type_part}_{option}"

            await self._async_apply_option(option, content_id, new_matte_id)
            _LOGGER.debug(
                "Matte color changed to %s (full id: %s)", option, new_matte_id
            )
        except HomeAssistantError:
            raise
        except Exception as ex:
            raise HomeAssistantError(f"Error changing matte color: {ex}") from ex


# ══════════════════════════════════════════════════════════════════════════
# Art Mode motion sensor selects (Frame models with a motion sensor)
# ══════════════════════════════════════════════════════════════════════════


class SamsungTVArtMotionSelectBase(SelectEntity):
    """Base class for Art Mode motion-sensor select entities.

    Only created when get_artmode_settings reports the corresponding item
    for this TV (motion_sensitivity / motion_timer), since the underlying
    motion sensor is not present on every Frame model. The option list is
    read from the item's valid_values rather than hard-coded, so it follows
    whatever this firmware actually supports.
    """

    _attr_has_entity_name = True
    _attr_should_poll = True
    _setting_name = ""  # overridden by subclass
    _cache: ArtSelectCache | None = None

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        art_api: SamsungTVAsyncArt,
        device_name: str,
        device_unique_id: str,
        options: list[str],
        current: str | None,
        cache: ArtSelectCache | None = None,
    ) -> None:
        self.hass = hass
        self._entry = entry
        self._art_api = art_api
        self._device_name = device_name
        self._device_unique_id = device_unique_id
        self._attr_options = options
        self._attr_current_option = current
        self._cache = cache
        self._remember()

    def _remember(self) -> None:
        """Keep the options and value across a restart."""
        if self._cache is not None:
            self._cache.remember(
                self._setting_name, self._attr_options, self._attr_current_option
            )

    def set_from_tv(self, options: list[str], value: str) -> None:
        """Replace the values kept from before a restart by the TV's own."""
        self._attr_options = options
        self._attr_current_option = value
        self._remember()
        if self.platform is not None:
            self.async_write_ha_state()

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self._device_unique_id)},
            name=self._device_name,
        )

    def _tv_powered_off(self) -> bool:
        """True when the TV is off (and not in Art Mode) — skip art polling.

        Polling ``get_artmode_settings`` over the art WebSocket while the TV is
        powered off keeps poking the (sleeping) art-app for nothing and can wedge
        it overnight. Mirror the switch: rely on the media_player's already
        published state + ``art_mode_status`` attribute instead of issuing our
        own TV request, so this never adds traffic to a TV that's off.
        """
        state = self._media_player_state()
        if state is None:
            return False  # unknown → don't suppress
        if state.state not in (STATE_OFF, "unavailable"):
            return False  # TV is on
        # media_player off/unavailable → TV off UNLESS Art Mode is active
        return state.attributes.get("art_mode_status") != "on"

    def _tv_on_outside_art_mode(self) -> bool:
        """True when the TV is on and reports, positively, Art Mode off.

        These are Art Mode settings: a Frame showing an input or an app does not
        answer get_artmode_settings, so each 30 s poll waited for its timeout.
        Three such selects tripped the art channel's wedge breaker every few
        minutes for hours while a streaming app was on screen, with a warning
        each time and "Update ... is taking over 10 seconds" twice a minute.
        The same gate the Frame Art coordinator already applies to its art-only
        reads (#273). Only an explicit "off" counts: an unknown status still
        polls, so the values are read on a TV that never reports one.
        """
        state = self._media_player_state()
        return (
            state is not None
            and state.state not in (STATE_OFF, "unavailable")
            and state.attributes.get("art_mode_status") == "off"
        )

    def _media_player_state(self):
        """The published state of this TV's media player, or None."""
        ent_reg = er.async_get(self.hass)
        for entity in er.async_entries_for_config_entry(ent_reg, self._entry.entry_id):
            if entity.domain == "media_player":
                return self.hass.states.get(entity.entity_id)
        return None

    async def _async_set(self, option: str) -> None:
        """To be implemented by subclass: call the matching art_api setter."""
        raise NotImplementedError

    async def async_select_option(self, option: str) -> None:
        try:
            await self._async_set(option)
            self._attr_current_option = option
            self._remember()
            self.async_write_ha_state()
        except Exception as ex:
            raise HomeAssistantError(
                f"Failed to set {self._setting_name}: {ex}"
            ) from ex

    async def async_update(self) -> None:
        # Don't touch the art channel while the TV is off: it's pointless (the
        # art-app is asleep) and the constant overnight polling can wedge the
        # art-app by morning. Nor while the TV shows an input or an app: the
        # art-app does not answer then. Keep the last known value instead.
        if self._tv_powered_off() or self._tv_on_outside_art_mode():
            return
        try:
            item = await self._art_api.get_artmode_settings(self._setting_name)
            if item and isinstance(item, dict):
                value = item.get("value")
                if isinstance(value, str) and value in self._attr_options:
                    self._attr_current_option = value
                    self._remember()
        except Exception as ex:
            _LOGGER.debug("Could not refresh %s: %s", self._setting_name, ex)


class SamsungTVArtMotionSensitivitySelect(SamsungTVArtMotionSelectBase):
    """Select entity for Art Mode motion sensitivity."""

    _attr_icon = "mdi:motion-sensor"
    _setting_name = "motion_sensitivity"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._attr_unique_id = f"{self._device_unique_id}_art_motion_sensitivity"
        self._attr_translation_key = "art_motion_sensitivity"

    async def _async_set(self, option: str) -> None:
        await self._art_api.set_motion_sensitivity(option)


class SamsungTVArtMotionTimerSelect(SamsungTVArtMotionSelectBase):
    """Select entity for Art Mode motion timer."""

    _attr_icon = "mdi:timer-outline"
    _setting_name = "motion_timer"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._attr_unique_id = f"{self._device_unique_id}_art_motion_timer"
        self._attr_translation_key = "art_motion_timer"

    async def _async_set(self, option: str) -> None:
        await self._art_api.set_motion_timer(option)


class SamsungTVArtBrightnessSensorSelect(SamsungTVArtMotionSelectBase):
    """Select entity for the Art Mode ambient brightness sensor (on/off).

    The TV reports this setting's current value but no valid_values, so the
    options are fixed to off/on (per the firmware, the only accepted values).
    """

    _attr_icon = "mdi:brightness-auto"
    _setting_name = "brightness_sensor_setting"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._attr_unique_id = f"{self._device_unique_id}_art_brightness_sensor"
        self._attr_translation_key = "art_brightness_sensor"

    async def _async_set(self, option: str) -> None:
        await self._art_api.set_brightness_sensor_setting(option)


# ══════════════════════════════════════════════════════════════════════════
# Picture Mode select entity (SmartThings)
# ══════════════════════════════════════════════════════════════════════════


class SamsungTVPictureModeSelect(SelectEntity):
    """Select entity for Samsung TV picture mode (Standard, Movie, Dynamic, etc.)."""

    _attr_icon = "mdi:image-filter-hdr"
    _attr_has_entity_name = True
    _attr_should_poll = True

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        device_name: str,
        device_unique_id: str,
        api_key: str,
        device_id: str,
        session,
        mobilebff: SamsungMobileBFF | None = None,
    ) -> None:
        self.hass = hass
        self._entry = entry
        self._mobilebff = mobilebff
        self._unsub_local: Callable[[], None] | None = None
        self._device_name = device_name
        self._device_unique_id = device_unique_id
        self._api_key = api_key
        self._device_id = device_id
        self._session = session

        self._attr_unique_id = f"{device_unique_id}_picture_mode"
        self._attr_translation_key = "st_picture_mode"
        self._attr_options: list[str] = []
        self._attr_current_option: str | None = None

        # Map display name -> API id (e.g. "Standard" -> "modeStandard")
        self._mode_map: dict[str, str] = {}
        # Which capability the TV uses
        self._capability: str | None = None
        # Cooldown: skip polls briefly after setting a mode
        self._skip_poll_until: float = 0
        # After a set, remember the desired mode and hold it until the cloud
        # confirms it — SmartThings lags ~30-45s, so a plain short skip lets a
        # stale "old mode" poll revert the selection (issue #116).
        self._pending_mode: str | None = None
        self._pending_until: float = 0
        # Subscription to media_player source changes: the picture-mode list is
        # per-input, so refresh immediately on an input switch instead of
        # waiting for the next ST poll.
        self._unsub_source_track: Callable[[], None] | None = None
        self._tracked_source: str | None = None

    async def async_added_to_hass(self) -> None:
        """Subscribe to media_player source changes for an instant refresh."""
        await super().async_added_to_hass()
        if self._mobilebff is not None:
            self._unsub_local = self._mobilebff.add_listener(self._local_changed)
        mp_id = self._get_media_player_entity_id()
        if not mp_id:
            return
        state = self.hass.states.get(mp_id)
        self._tracked_source = state.attributes.get("source") if state else None
        self._unsub_source_track = async_track_state_change_event(
            self.hass, [mp_id], self._async_source_changed
        )

    async def async_will_remove_from_hass(self) -> None:
        """Drop the source-change subscription."""
        if self._unsub_source_track is not None:
            self._unsub_source_track()
            self._unsub_source_track = None
        if self._unsub_local is not None:
            self._unsub_local()
            self._unsub_local = None

    @callback
    def _local_changed(self) -> None:
        """The TV pushed its picture-mode list or current mode."""
        if self._apply_local() and self.platform is not None:
            self.async_write_ha_state()

    def _apply_local(self) -> bool:
        """Take the list and current mode from the TV's quick settings.

        Local and per input, pushed within a second of a change: preferred to
        the SmartThings list, which lagged an input switch and on a Frame 2024
        lacked FILMMAKER MODE while the TV offered it. The labels are the TV's
        own, in its menu language, like the SmartThings names, so the
        select_picture_mode service maps them the same way. Returns False when
        the channel has nothing, so the caller falls back to SmartThings.
        """
        layer = self._mobilebff.picture_modes if self._mobilebff else None
        if layer is None:
            return False
        options = layer.labels
        current = layer.current_label
        if self._pending_mode is not None:
            if current == self._pending_mode or time.time() >= self._pending_until:
                self._pending_mode = None
                self._pending_until = 0
            else:
                current = self._pending_mode
        if current is not None and current not in options:
            options = [*options, current]
        changed = options != self._attr_options or current != self._attr_current_option
        self._attr_options = options
        if current is not None:
            self._attr_current_option = current
        return changed

    @callback
    def _async_source_changed(self, event) -> None:
        """Force an immediate picture-mode refresh when the input changed.

        Samsung exposes a different supportedPictureModes per input; the source
        attribute is the local, instant signal for an input switch, so schedule
        a forced update rather than waiting up to a full ST poll cycle.
        """
        new_state = event.data.get("new_state")
        new_source = new_state.attributes.get("source") if new_state else None
        if new_source == self._tracked_source:
            return
        self._tracked_source = new_source
        # Clear any short post-set skip so the refresh isn't swallowed, and let
        # async_update rebuild the option list from the fresh per-input payload.
        self._skip_poll_until = 0
        self.async_schedule_update_ha_state(force_refresh=True)

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self._device_unique_id)},
            name=self._device_name,
        )

    @property
    def available(self) -> bool:
        """Only available when we have options loaded."""
        return len(self._attr_options) > 0

    def _get_api_key(self) -> str:
        """Get current API key, refreshing from entry data for OAuth.

        The oauth_token is preferred whenever present, regardless of the
        entry's auth_method label: OAuth-created entries can be labeled
        "pat" (the access token doubles as the API key), and after a token
        refresh the oauth_token always holds the current access token.
        """
        entry = self.hass.config_entries.async_get_entry(self._entry.entry_id)
        if entry:
            oauth_token = entry.data.get(CONF_OAUTH_TOKEN)
            if isinstance(oauth_token, dict):
                new_key = oauth_token.get("access_token")
                if new_key:
                    self._api_key = new_key
                    return new_key
            api_key = entry.data.get(CONF_API_KEY)
            if api_key:
                self._api_key = api_key
        return self._api_key

    async def _rest_get_capability_status(self, capability: str) -> dict | None:
        """Fetch capability status via SmartThings REST API."""
        api_key = self._get_api_key()
        url = (
            f"{_API_DEVICES}/{self._device_id}"
            f"/components/main/capabilities/{capability}/status"
        )
        try:
            async with shared_json_get(
                self._session,
                url,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Accept": "application/json",
                },
            ) as resp:
                if resp.status != 200:
                    return None
                return await resp.json()
        except Exception as ex:
            _LOGGER.debug("Error fetching picture mode capability: %s", ex)
            return None

    @staticmethod
    def _parse_supported_modes(
        data: dict,
    ) -> tuple[dict[str, str], list[str]] | None:
        """Extract (name->id map, options list) from a capability status payload.

        Prefers ``supportedPictureModesMap`` (id+name), falls back to
        ``supportedPictureModes`` (names only, empty map). Returns None when
        neither is present so callers can keep the previous list.
        """
        raw_map = data.get("supportedPictureModesMap", {}).get("value")
        if raw_map:
            new_map: dict[str, str] = {}
            for entry in raw_map:
                if isinstance(entry, dict):
                    m_id = entry.get("id", "")
                    m_name = entry.get("name", m_id)
                elif isinstance(entry, str):
                    m_id = m_name = entry
                else:
                    continue
                if m_id:
                    new_map[m_name] = m_id
            if new_map:
                return new_map, list(new_map.keys())
        raw_list = data.get("supportedPictureModes", {}).get("value")
        if raw_list and isinstance(raw_list, list):
            return {}, list(raw_list)
        return None

    async def async_fetch_picture_modes(self) -> None:
        """Fetch picture mode list and current mode from SmartThings REST API."""
        for cap_name in ("samsungvd.pictureMode", "custom.picturemode"):
            data = await self._rest_get_capability_status(cap_name)
            if not data:
                continue

            parsed = self._parse_supported_modes(data)
            if parsed is not None:
                self._mode_map, self._attr_options = parsed
                self._capability = cap_name

            # Read current mode
            raw_mode = data.get("pictureMode", {}).get("value")
            if raw_mode and self._attr_options:
                if self._mode_map:
                    reverse = {v: k for k, v in self._mode_map.items()}
                    self._attr_current_option = reverse.get(raw_mode, raw_mode)
                else:
                    self._attr_current_option = raw_mode
                # The TV's local list and mode, if they already arrived, stay
                # the ones shown.
                self._apply_local()

                if self.platform is not None:
                    self.async_write_ha_state()

                _LOGGER.debug(
                    "Picture mode: current=%s, options=%s (cap=%s)",
                    self._attr_current_option,
                    self._attr_options,
                    cap_name,
                )
                return

        _LOGGER.debug("No picture mode capability found on this TV")

    async def async_select_option(self, option: str) -> None:
        """Called when user picks a new picture mode.

        Delegates to the samsungtv_smart.select_picture_mode service which
        uses the SmartThingsTV instance (with active OAuth token refresh).
        Direct REST calls from select.py used a potentially stale token.
        """
        # Find the media_player entity for this device
        entity_id = self._get_media_player_entity_id()
        if not entity_id:
            _LOGGER.error(
                "Picture mode: no media_player entity found for %s",
                self._device_name,
            )
            return

        try:
            await self.hass.services.async_call(
                DOMAIN,
                "select_picture_mode",
                {"entity_id": entity_id, "picture_mode": option},
                blocking=True,
            )
            _LOGGER.debug("Picture mode set to %s via service", option)

            self._attr_current_option = option
            self.async_write_ha_state()
            # Short blind skip to let the TV apply the change, then hold the
            # desired value until SmartThings actually reports it (cloud lag
            # can be 30-45s). Without the hold, a poll in between reads the OLD
            # mode and reverts the selection (issue #116).
            now = time.time()
            self._skip_poll_until = now + 5
            self._pending_mode = option
            self._pending_until = now + 60

        except Exception as ex:
            _LOGGER.error("Error setting picture mode to %s: %s", option, ex)

    def _get_media_player_entity_id(self) -> str | None:
        """Find the media_player entity for this TV."""
        from homeassistant.helpers import entity_registry as er

        registry = er.async_get(self.hass)
        for entity in registry.entities.get_entries_for_config_entry_id(
            self._entry.entry_id
        ):
            if entity.domain == "media_player":
                return entity.entity_id
        return None

    def _tv_powered_off(self) -> bool:
        """True when the linked TV is off (and not showing Art) — skip ST poll.

        The picture mode cannot change while the TV is off, so there's nothing
        to fetch from the SmartThings cloud; polling anyway just burns API
        calls. Read the media_player's already-published HA state instead of
        issuing our own request (mirrors the art selects / sensors).
        """
        mp_id = self._get_media_player_entity_id()
        if not mp_id:
            return False  # unknown → don't suppress
        state = self.hass.states.get(mp_id)
        if state is None:
            return False
        if state.state not in (STATE_OFF, "unavailable"):
            return False  # TV is on
        # A Frame showing Art also reports "off" — keep polling in that case.
        return state.attributes.get("art_mode_status") != "on"

    async def async_update(self) -> None:
        """Poll current picture mode from SmartThings."""
        # The TV's own quick settings, when the local channel is open, make
        # the cloud read redundant.
        if self._mobilebff is not None and self._mobilebff.picture_modes:
            self._apply_local()
            return
        if not self._capability:
            return

        # Skip polling briefly after a mode change to let the TV apply it
        if time.time() < self._skip_poll_until:
            return

        # Local WS is primary: don't hit the ST cloud while the TV is off.
        if self._tv_powered_off():
            return

        data = await self._rest_get_capability_status(self._capability)
        if not data:
            return

        # Rebuild the supported-mode list from the SAME response every poll.
        # Samsung's picture-mode list is PER-INPUT (a PC/Graphic source exposes
        # only Entertain/Graphic, a normal source exposes Movie/Standard/…), and
        # the cloud updates supportedPictureModesMap when the active input
        # changes. Fetching it once at startup left the dropdown stuck on the
        # previous input's modes — and merely appending the current mode built a
        # bogus merged list of two source profiles (issue #116 follow-up). So
        # REPLACE the options from the fresh map whenever it changed.
        parsed = self._parse_supported_modes(data)
        if parsed is not None:
            new_map, new_options = parsed
            if new_options != self._attr_options or new_map != self._mode_map:
                _LOGGER.debug(
                    "Picture mode: supported list changed %s -> %s (input switch?)",
                    self._attr_options,
                    new_options,
                )
                self._mode_map = new_map
                self._attr_options = new_options

        raw_mode = data.get("pictureMode", {}).get("value")
        if not raw_mode:
            return

        if self._mode_map:
            reverse = {v: k for k, v in self._mode_map.items()}
            new_mode = reverse.get(raw_mode, raw_mode)
        else:
            new_mode = raw_mode

        # Safety net: the freshly-fetched list should already contain the
        # current mode, but if the cloud briefly reports a mode not yet in its
        # own supported list, keep the entity valid by including it (the next
        # poll's rebuild reconciles). This no longer accumulates stale modes,
        # since the list is rebuilt above rather than only appended to.
        if new_mode not in self._attr_options:
            self._attr_options = [*self._attr_options, new_mode]
            if raw_mode != new_mode:
                self._mode_map[new_mode] = raw_mode

        # Hold the just-set mode until the cloud confirms it. While a set is
        # pending: if the cloud now reports our desired mode, it's confirmed;
        # if it still reports the old value (cloud lag), keep our selection
        # instead of reverting. After the grace window we accept whatever the
        # cloud says (covers a genuine change made on the TV itself).
        if self._pending_mode is not None:
            if new_mode == self._pending_mode:
                self._pending_mode = None
                self._pending_until = 0
            elif time.time() < self._pending_until:
                _LOGGER.debug(
                    "Picture mode: cloud still reports %s, holding pending %s",
                    new_mode,
                    self._pending_mode,
                )
                return
            else:
                # Grace expired without confirmation — give up on the pending
                # value and accept the cloud's reading below.
                self._pending_mode = None
                self._pending_until = 0

        if new_mode != self._attr_current_option:
            _LOGGER.debug(
                "Picture mode updated: %s -> %s", self._attr_current_option, new_mode
            )
            self._attr_current_option = new_mode


# ══════════════════════════════════════════════════════════════════════════
# Quick settings (local mobilebff channel)
# ══════════════════════════════════════════════════════════════════════════

# The TV's quick settings offered as selects: layer id -> translation key.
# Left out: picture mode (its own select), audio language (options all read
# "Undefined (Unknown)" and change per programme), and the one-element entries
# that only open a menu (all settings, network, Bluetooth, Multi View,
# subtitles, sound output, brightness).
QUICK_SETTING_LAYERS = {
    "s/setting.layer.soundmode": "qs_sound_mode",
    "s/setting.layer.aitech": "qs_ai_mode",
    "s/setting.layer.energysavingsolution": "qs_energy_saving_solution",
    "s/setting.layer.sleeptimer": "qs_sleep_timer",
    "s/setting.layer.gamemode": "qs_game_mode",
    "s/setting.layer.automotion": "qs_picture_clarity",
    "s/setting.layer.contrastenhancer": "qs_contrast_enhancer",
    "s/setting.layer.colortone": "qs_color_tone",
    "s/setting.layer.colorspace": "qs_color_space",
    "s/setting.layer.audioformat": "qs_digital_audio_format",
    "s/setting.layer.picturesize": "qs_picture_size",
}

# Layers that are a choice on some inputs and a plain menu link, with a single
# element, on others: offered only while there is something to choose.
MENU_WHEN_SINGLE = frozenset({"s/setting.layer.picturesize"})


def quick_setting_is_choice(layer: SettingLayer) -> bool:
    """False for a layer that only opens a menu at the moment."""
    return layer.layer_id not in MENU_WHEN_SINGLE or len(layer.elements) > 1


def quick_setting_options(layer: SettingLayer) -> list[str]:
    """Option labels, made unique (a select cannot offer one label twice)."""
    options: list[str] = []
    for index, element in enumerate(layer.elements):
        label = element.label or element.element_id.rpartition("@")[2] or str(index)
        while label in options:
            label = f"{label} ({index + 1})"
        options.append(label)
    return options


class SamsungTVQuickSettingSelect(SelectEntity):
    """One of the TV's quick settings, read and set over the local channel.

    The options and their labels are the TV's own, in its menu language, and
    change with the input (sound mode offers Standard alone while a receiver
    has the sound). A change made with the remote is pushed within a second.
    Selecting an option counts as done only once the TV reports it.
    Unavailable while the channel is closed (TV off, in Art Mode) or when the
    TV greys the setting out.
    """

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self,
        mobilebff: SamsungMobileBFF,
        layer_id: str,
        translation_key: str,
        device_name: str,
        device_unique_id: str,
    ) -> None:
        self._mobilebff = mobilebff
        self._layer_id = layer_id
        self._device_name = device_name
        self._device_unique_id = device_unique_id
        self._attr_translation_key = translation_key
        self._attr_unique_id = f"{device_unique_id}_{translation_key}"
        self._attr_options: list[str] = []
        self._attr_current_option: str | None = None
        self._unsub: Callable[[], None] | None = None
        self._last_available: bool | None = None
        self._refresh()

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(identifiers={(DOMAIN, self._device_unique_id)})

    @property
    def _layer(self) -> SettingLayer | None:
        return self._mobilebff.layers.get(self._layer_id)

    @property
    def available(self) -> bool:
        layer = self._layer
        return (
            self._mobilebff.connected
            and layer is not None
            and quick_setting_is_choice(layer)
            and not layer.greyed_out
        )

    def _refresh(self) -> bool:
        layer = self._layer
        if layer is None:
            return False
        options = quick_setting_options(layer)
        current = options[layer.current] if layer.current is not None else None
        changed = options != self._attr_options or current != self._attr_current_option
        self._attr_options = options
        self._attr_current_option = current
        return changed

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._unsub = self._mobilebff.add_listener(self._changed)

    async def async_will_remove_from_hass(self) -> None:
        if self._unsub is not None:
            self._unsub()
            self._unsub = None
        await super().async_will_remove_from_hass()

    @callback
    def _changed(self) -> None:
        # Every push of any setting lands here (ten entities per TV): write only
        # what this one shows, its options or availability, when it changed.
        changed = self._refresh()
        available = self.available
        if changed or available != self._last_available:
            self._last_available = available
            self.async_write_ha_state()

    async def async_select_option(self, option: str) -> None:
        layer = self._layer
        if layer is None or not self._mobilebff.connected:
            raise HomeAssistantError(
                "The TV's quick settings are not reachable (TV off or in Art Mode)."
            )
        options = quick_setting_options(layer)
        if option not in options:
            raise HomeAssistantError(
                f"'{option}' is not offered now; the TV offers {options}."
            )
        index = options.index(option)
        if layer.elements[index].dim:
            raise HomeAssistantError(f"The TV has '{option}' greyed out right now.")
        result = await self._mobilebff.async_apply_setting(self._layer_id, index)
        title = layer.elements[index].title or self._layer_id
        if result == SETTING_UNREPORTED:
            # The TV said "ok" and then reported nothing: a change that raises
            # power use waits for OK on its screen (2026 Frame Pro AI Mode
            # #404, S95D Game Mode #510). The entity follows the TV's own
            # report, so it updates as soon as OK is pressed.
            raise HomeAssistantError(
                f"The TV accepted '{option}' ({title}) but has not applied it: "
                "it is most likely asking for confirmation on its screen "
                '("may increase power consumption"). Press OK on the remote; '
                "it applies at once. In an automation, mark this step "
                "continue_on_error: true and send KEY_ENTER next."
            )
        if result != SETTING_APPLIED:
            raise HomeAssistantError(f"The TV did not apply '{option}' ({title}).")
        self._refresh()
        self.async_write_ha_state()


# ══════════════════════════════════════════════════════════════════════════
# Source (mirror of the media player's source list)
# ══════════════════════════════════════════════════════════════════════════


class SamsungTVSourceSelect(SelectEntity):
    """The media player's source list and source, as a select.

    Reported on a Frame 2024: the media player published
    ``source_list: TV, CINEMA 60``, yet the Home Assistant mobile app's media
    player dialog offered TV alone. A select shows every option on every
    client and is easy to use on a dashboard or in an automation. It mirrors
    the media player's published state (no request of its own) and selecting
    calls ``media_player.select_source``, so it takes the same path: inputs,
    apps and channels alike.
    """

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "source"
    _attr_icon = "mdi:import"

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        device_name: str,
        device_unique_id: str,
    ) -> None:
        self.hass = hass
        self._entry_id = entry.entry_id
        self._device_name = device_name
        self._device_unique_id = device_unique_id
        self._attr_unique_id = f"{device_unique_id}_source"
        self._attr_options: list[str] = []
        self._attr_current_option: str | None = None
        self._attr_available = False
        self._mp_entity_id: str | None = None
        self._unsub: Callable[[], None] | None = None

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(identifiers={(DOMAIN, self._device_unique_id)})

    def _media_player_entity_id(self) -> str | None:
        registry = er.async_get(self.hass)
        for entity in registry.entities.get_entries_for_config_entry_id(self._entry_id):
            if entity.domain == "media_player":
                return entity.entity_id
        return None

    def _apply(self, state) -> bool:
        """Copy the media player's sources; True when what is shown changed."""
        options: list[str] = []
        current = None
        available = False
        if state is not None and state.state not in (
            STATE_OFF,
            "unavailable",
            "unknown",
        ):
            raw = state.attributes.get("source_list") or []
            for item in raw:
                if isinstance(item, str) and item and item not in options:
                    options.append(item)
            source = state.attributes.get("source")
            if source == DEFAULT_APP:
                # "TV/HDMI" is the media player's placeholder for "a TV input,
                # not identified" (no app in front, and no SmartThings or
                # source-list entry naming the input). Promoted to an option it
                # looked selectable, and select_source("TV/HDMI") matches no
                # source, app or channel, so picking it did nothing (#409).
                # No current option is the honest reading.
                source = None
            if isinstance(source, str) and source:
                # The media player's current source is not always one of the
                # presets (live TV, a channel, an app the home screen doesn't
                # list). Show it anyway — a select whose current_option is not
                # in its options reads "Unknown", so add it rather than leave
                # the entity blank whenever nothing from the list is selected.
                if source not in options:
                    options.append(source)
                current = source
            available = bool(options)
        if not options:
            # Keep the last list while the TV is off, so the entity's options
            # (and automations that name them) do not vanish.
            options = self._attr_options
        changed = (
            options != self._attr_options
            or current != self._attr_current_option
            or available != self._attr_available
        )
        self._attr_options = options
        self._attr_current_option = current
        self._attr_available = available
        return changed

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._mp_entity_id = self._media_player_entity_id()
        if self._mp_entity_id is None:
            return
        self._apply(self.hass.states.get(self._mp_entity_id))
        self._unsub = async_track_state_change_event(
            self.hass, [self._mp_entity_id], self._media_player_changed
        )

    async def async_will_remove_from_hass(self) -> None:
        if self._unsub is not None:
            self._unsub()
            self._unsub = None
        await super().async_will_remove_from_hass()

    @callback
    def _media_player_changed(self, event) -> None:
        if self._apply(event.data.get("new_state")):
            self.async_write_ha_state()

    async def async_select_option(self, option: str) -> None:
        if self._mp_entity_id is None:
            raise HomeAssistantError(f"No media player found for {self._device_name}.")
        await self.hass.services.async_call(
            "media_player",
            "select_source",
            {"entity_id": self._mp_entity_id, "source": option},
            blocking=True,
        )


# ══════════════════════════════════════════════════════════════════════════
# IP Control expert picture selects (ip_settings.py)
# ══════════════════════════════════════════════════════════════════════════


# Key of the learned TV values in the select's restore data.
LEARNED_VALUES = "learned_values"


class SamsungTVIPSettingSelect(IPSettingEntity, SelectEntity, RestoreEntity):
    """An IP Control enum setting (Auto Motion Plus, sound mode...)."""

    _state_coordinator: Any | None = None
    _state_unsub: Callable[[], None] | None = None

    def __init__(self, *args, **kwargs) -> None:
        """Initialize the select."""
        super().__init__(*args, **kwargs)
        setting: IPSetting = self._setting
        self._to_tv = dict(setting.options or {})
        self._from_tv = {tv: key for key, tv in self._to_tv.items()}
        self._from_tv.update(setting.read_aliases or {})
        self._attr_options = list(self._to_tv)
        self._attr_current_option = None

    @property
    def extra_restore_state_data(self) -> ExtraStoredData | None:
        """Keep the learned values: the TV has no call that lists them."""
        if not self._setting.learn:
            return None
        base = self._setting.options or {}
        return RestoredExtraData(
            {LEARNED_VALUES: [tv for key, tv in self._to_tv.items() if key not in base]}
        )

    async def async_added_to_hass(self) -> None:
        """Offer the values learned before the restart or reload."""
        await super().async_added_to_hass()
        if not self._setting.learn:
            return
        if (stored := await self.async_get_last_extra_data()) is not None:
            values = stored.as_dict().get(LEARNED_VALUES)
            for value in values if isinstance(values, list) else ():
                if isinstance(value, str):
                    self._learn(value)
        self._bind_state_poll()

    async def async_will_remove_from_hass(self) -> None:
        """Stop following the shared state poll."""
        if self._state_unsub is not None:
            self._state_unsub()
            self._state_unsub = None
        self._state_coordinator = None
        await super().async_will_remove_from_hass()

    async def async_update(self) -> None:
        """Read the setting, and follow the shared poll once it exists."""
        self._bind_state_poll()
        await super().async_update()

    def _bind_state_poll(self) -> None:
        """Follow the shared state poll; it may be set up after this entity."""
        if self._setting.state_field is None:
            return
        coordinator = state_coordinator(self.hass, self._entry_id)
        if coordinator is self._state_coordinator:
            return
        if self._state_unsub is not None:
            self._state_unsub()
            self._state_unsub = None
        self._state_coordinator = coordinator
        if coordinator is not None:
            self._state_unsub = coordinator.async_add_listener(self._state_poll_updated)

    @callback
    def _state_poll_updated(self) -> None:
        """Take the value from the shared poll, which reads the TV more often."""
        reading = shared_field(self._state_coordinator, self._setting.state_field)
        if reading is None or not _tv_normal_viewing(self.hass, self._entry_id):
            return
        value, observed_at = reading
        if not isinstance(value, str) or not value.strip():
            return
        before = (self._attr_options, self._attr_current_option)
        self._learn(value)
        # A poll sent before this entity's own last read or write is older.
        if self._live and observed_at > (self._last_read or 0.0):
            self._attr_current_option = self._from_tv.get(value)
        if before != (self._attr_options, self._attr_current_option):
            self.async_write_ha_state()

    def _learn(self, value: str) -> None:
        """Offer a value this model has beyond the base list, from now on."""
        if value.strip().casefold() in {"", "unknown", "unavailable", "none", "null"}:
            return  # not a mode, and it would be kept for good
        setting = self._setting
        values = [value]
        if setting.linked_prefix and value.startswith(setting.linked_prefix):
            values = [*setting.linked, value]
        for tv_value in values:
            if tv_value in self._from_tv:
                continue
            key = re.sub(r"[^a-z0-9]+", "_", tv_value.lower()).strip("_")
            if not key:
                continue
            if key not in self._to_tv:
                # Written back verbatim, as the TV reported it.
                self._to_tv[key] = tv_value
                self._attr_options = [*self._attr_options, key]
            self._from_tv[tv_value] = key

    def _apply(self, value) -> None:
        if value and self._setting.learn:
            self._learn(str(value))
        self._attr_current_option = self._from_tv.get(value) if value else None

    async def async_select_option(self, option: str) -> None:
        """Send the option to the TV."""
        if option not in self._to_tv:
            raise HomeAssistantError(f"Unknown option {option!r}")
        await self._async_write(self._to_tv[option])
