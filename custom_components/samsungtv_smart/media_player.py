"""Support for interface with an Samsung TV."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import timedelta
from enum import Enum
from functools import partial
import logging
import math
import os
import re
from socket import error as socketError
import time
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlparse

from aiohttp import ClientConnectionError, ClientResponseError, ClientSession
import voluptuous as vol
from wakeonlan import send_magic_packet
from websocket import WebSocketTimeoutException

from homeassistant.components import media_source
from homeassistant.components.media_player import (
    ATTR_MEDIA_ENQUEUE,
    ATTR_MEDIA_EXTRA,
    MediaPlayerDeviceClass,
    MediaPlayerEnqueue,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
    MediaType,
)
from homeassistant.components.media_player.browse_media import (
    async_process_play_media_url,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    CONF_API_KEY,
    CONF_BROADCAST_ADDRESS,
    CONF_DEVICE_ID,
    CONF_HOST,
    CONF_PORT,
    CONF_SERVICE,
    CONF_SERVICE_DATA,
    CONF_TIMEOUT,
    CONF_TOKEN,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_OFF,
    STATE_ON,
)
from homeassistant.core import DOMAIN as HA_DOMAIN
from homeassistant.core import HomeAssistant, SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_entry_oauth2_flow
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_platform
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.service import CONF_SERVICE_ENTITY_ID, async_call_from_config
from homeassistant.helpers.storage import STORAGE_DIR
from homeassistant.util import Throttle
from homeassistant.util import dt as dt_util
from homeassistant.util.async_ import run_callback_threadsafe

from . import (
    async_get_smartthings_api_key,
    get_oauth_refresh_lock,
    get_smartthings_api_key,
    is_invalid_grant_error,
    is_oauth_token_invalid,
    set_oauth_refresh_in_progress,
    set_oauth_token_invalid,
    start_oauth_reauth,
    update_shared_oauth_token,
)
from .api.art import SamsungTVAsyncArt, parse_matte_options
from .api.ipcontrol import (
    ERROR_METHOD_NOT_FOUND,
    PICTURE_MODE_OPTIONS,
    PowerOffResult,
    SamsungIPControl,
    SamsungIPControlAuthError,
    SamsungIPControlError,
    SamsungIPControlModeLockedError,
    SamsungIPControlUnsupportedError,
    async_power_off,
)
from .api.samsungcast import SamsungCastTube
from .api.samsungws import (
    App,
    ArtModeStatus,
    HttpApiError,
    ResponseError,
    SamsungTVAsyncRest,
    SamsungTVWS,
)
from .api.smartthings import SmartThingsCapabilityUnsupported, SmartThingsTV, STStatus
from .api.upnp import SamsungUPnP
from .art_files import art_dir, art_file_url, art_url
from .art_mode_guard import (
    ArtModeWriteSuppressed,
    guard_for,
    settle_after_source_switch,
)
from .browser_notify import (
    REASON_NOT_PAIRED,
    REASON_REFUSED,
    clear_browser_url_notice,
    notify_browser_url_not_passed,
)
from .const import (
    ART_APP_ID,
    ATTR_ART_PICTURE_MODE,
    ATTR_BRIGHTNESS,
    ATTR_CATEGORY_ID,
    ATTR_COLOR_TEMPERATURE,
    ATTR_CONTENT_ID,
    ATTR_DELAY,
    ATTR_DURATION,
    ATTR_ENABLED,
    ATTR_FILE_PATH,
    ATTR_FILE_TYPE,
    ATTR_FILTER_ID,
    ATTR_MATTE_ID,
    ATTR_SCREEN_RESOLUTION,
    ATTR_SHOW,
    ATTR_SHUFFLE,
    ATTR_STATUS,
    ATTR_SUB_CATEGORY_ID,
    ATTR_TEXT,
    ATTR_WAKE,
    AUTH_METHOD_OAUTH,
    AUTH_METHOD_ST_ENTRY,
    CONF_APP_LAUNCH_METHOD,
    CONF_APP_LIST,
    CONF_APP_LOAD_METHOD,
    CONF_ART_EXIT_SOURCE,
    CONF_ART_FOLDER_DELETE,
    CONF_ART_FOLDER_INTERVAL,
    CONF_ART_FOLDER_MATTE,
    CONF_ART_FOLDER_PATH,
    CONF_ART_FOLDER_PORTRAIT_FILL,
    CONF_ART_FOLDER_SHUFFLE,
    CONF_ART_FOLDER_SLIDESHOW,
    CONF_ART_FOLDER_SYNC,
    CONF_ART_ON_NON_FRAME,
    CONF_ART_PORT,
    CONF_AUTH_METHOD,
    CONF_CHANNEL_LIST,
    CONF_CHANNEL_LOGO_MAP,
    CONF_DUMP_APPS,
    CONF_ENABLE_IP_CONTROL,
    CONF_EXT_POWER_ENTITY,
    CONF_EXTERNAL_AUDIO_ENTITY,
    CONF_IP_CONTROL_ART_MODE,
    CONF_IP_CONTROL_FW_VERSION,
    CONF_IP_CONTROL_MODEL_ID,
    CONF_IP_CONTROL_POLL_INTERVAL,
    CONF_IP_CONTROL_TOKEN,
    CONF_LOGO_OPTION,
    CONF_OAUTH_TOKEN,
    CONF_PING_PORT,
    CONF_POWER_ON_METHOD,
    CONF_REPORT_ART_MODE_AS_OFF,
    CONF_REST_APP_LIST,
    CONF_REST_APP_POLL_INTERVAL,
    CONF_REST_PORT,
    CONF_SHOW_CHANNEL_NR,
    CONF_SLIDESHOW_API,
    CONF_SOURCE_LIST,
    CONF_ST_ENTRY_UNIQUE_ID,
    CONF_ST_PICTURE_MODE_CAPABILITY,
    CONF_ST_POLL_OFF_INTERVAL,
    CONF_ST_POLL_ON_INTERVAL,
    CONF_SUPPORTS_GET_BRIGHTNESS,
    CONF_SUPPORTS_GET_COLOR_TEMPERATURE,
    CONF_SYNC_TURN_OFF,
    CONF_SYNC_TURN_ON,
    CONF_TOGGLE_ART_MODE,
    CONF_USE_LOCAL_LOGO,
    CONF_USE_MUTE_CHECK,
    CONF_USE_ST_CHANNEL_INFO,
    CONF_USE_ST_STATUS_INFO,
    CONF_WOL_REPEAT,
    CONF_WS_NAME,
    DATA_ART_API,
    DATA_CFG,
    DATA_IP_ART_UNRELIABLE,
    DATA_IP_CONTROL_STATE_COORDINATOR,
    DATA_MOBILEBFF,
    DATA_OPTIONS,
    DATA_ST_STATUS,
    DEFAULT_APP,
    DEFAULT_ART_FOLDER_DELETE,
    DEFAULT_ART_FOLDER_INTERVAL,
    DEFAULT_ART_FOLDER_MATTE,
    DEFAULT_ART_FOLDER_PORTRAIT_FILL,
    DEFAULT_ART_FOLDER_SLIDESHOW,
    DEFAULT_IP_CONTROL_POLL_INTERVAL,
    DEFAULT_PORT,
    DEFAULT_REPORT_ART_MODE_AS_OFF,
    DEFAULT_REST_APP_LIST,
    DEFAULT_REST_APP_POLL_INTERVAL,
    DEFAULT_SOURCE_LIST,
    DEFAULT_ST_POLL_OFF_INTERVAL,
    DEFAULT_ST_POLL_ON_INTERVAL,
    DEFAULT_TIMEOUT,
    DOMAIN,
    HUE_SYNC_APP_ID,
    LOCAL_LOGO_PATH,
    MAX_WOL_REPEAT,
    SERVICE_ART_AVAILABLE,
    SERVICE_ART_CHANGE_MATTE,
    SERVICE_ART_DELETE,
    SERVICE_ART_FOLDER_SYNC,
    SERVICE_ART_GET_ARTMODE,
    SERVICE_ART_GET_BRIGHTNESS,
    SERVICE_ART_GET_COLOR_TEMPERATURE,
    SERVICE_ART_GET_CURRENT,
    SERVICE_ART_GET_DEVICE_INFO,
    SERVICE_ART_GET_MATTE_LIST,
    SERVICE_ART_GET_PHOTO_FILTER_LIST,
    SERVICE_ART_GET_THUMBNAIL,
    SERVICE_ART_GET_THUMBNAILS_BATCH,
    SERVICE_ART_IDENTIFY,
    SERVICE_ART_RECOVER,
    SERVICE_ART_RESTART_APP,
    SERVICE_ART_SELECT_IMAGE,
    SERVICE_ART_SET_ARTMODE,
    SERVICE_ART_SET_AUTO_ROTATION,
    SERVICE_ART_SET_BRIGHTNESS,
    SERVICE_ART_SET_COLOR_TEMPERATURE,
    SERVICE_ART_SET_FAVOURITE,
    SERVICE_ART_SET_PHOTO_FILTER,
    SERVICE_ART_SET_PICTURE_MODE,
    SERVICE_ART_SET_SLIDESHOW,
    SERVICE_ART_UPLOAD,
    SERVICE_ART_UPLOAD_BATCH,
    SERVICE_SELECT_PICTURE_MODE,
    SERVICE_SEND_TEXT,
    SERVICE_START_HUE_SYNC,
    SERVICE_STOP_HUE_SYNC,
    SIGNAL_ART_EXITED,
    SIGNAL_CONFIG_ENTITY,
    SIGNAL_WAKE_NUDGE,
    ST_POLL_OFF_DISABLED,
    ST_POLL_ON_DISABLED,
    STD_APP_LIST,
    TUNER_INPUT_SOURCES,
    WS_PREFIX,
    AppLaunchMethod,
    AppLoadMethod,
    PowerOnMethod,
    clamp_st_poll_off_interval,
    clamp_st_poll_on_interval,
    ip_control_port,
    st_poll_on_retry_delay,
)
from .entity import SamsungTVEntity
from .logo import LOGO_OPTION_DEFAULT, LocalImageUrl, Logo, LogoOption
from .picture_mode_keys import (
    picture_mode_ip_base,
    picture_mode_ip_value,
    picture_mode_ip_variant,
    picture_mode_ws_key,
)
from .st_errors import (
    StErrorKind,
    backoff_for,
    classify_st_error,
    clear_st_backoff,
    set_st_backoff,
    st_backoff_active,
)
from .token_notify import (
    METHOD_IP_CONTROL,
    METHOD_LOCAL,
    METHOD_SMARTTHINGS_BLOCKED,
    METHOD_SMARTTHINGS_QUOTA,
    clear_token_problem,
    forget_smartthings_access,
    notify_token_problem,
    report_smartthings_access,
)

ATTR_ART_MODE_STATUS = "art_mode_status"

# Media title shown when the Frame is displaying Art Mode. SmartThings reports
# the "running app" as "art" in that case; we surface a friendly title and use
# the currently displayed artwork (current.jpg) as the media image.
ART_MODE_MEDIA_TITLE = "Art Mode"
ATTR_IP_ADDRESS = "ip_address"
ATTR_PICTURE_MODE = "picture_mode"
ATTR_PICTURE_MODE_LIST = "picture_mode_list"
ATTR_CONFIG_ENTRY_ID = "config_entry_id"

REST_APP_STATUS_TIMEOUT = 2.0


class _SkipPowerOn(Exception):
    """Internal: leave the power-on block without sending the power key."""


CMD_OPEN_BROWSER = "open_browser"
# The TV browser's web-app ids, newest first: a 2025 Frame Pro on Tizen 10
# (#525), 2023-2024 Frames on Tizen 9, an older Smart Hub id. The REST status
# read answers 404 for an id the TV does not have. org.tizen.browser is the
# alias the REST launch also accepts, although its status read answers 404
# even while the browser runs.
BROWSER_APP_IDS = ("3202406035883", "3202010022079", "3201907018784")
BROWSER_APP_ALIAS = "org.tizen.browser"
# Seconds the remote's browser launch gets to bring the browser up.
BROWSER_SHOW_DELAY = 3
CMD_RUN_APP = "run_app"
CMD_RUN_APP_REMOTE = "run_app_remote"
CMD_RUN_APP_REST = "run_app_rest"
CMD_SEND_KEY = "send_key"
CMD_SEND_TEXT = "send_text"

# What the App launch method option calls each of them, for a message a user
# can act on.
APP_LAUNCH_METHOD_NAMES = {
    CMD_RUN_APP: "Standard",
    CMD_RUN_APP_REMOTE: "Remote",
    CMD_RUN_APP_REST: "REST",
}

# Both WebSocket launches are fire-and-forget: a 2026 Frame Pro accepts
# ms.application.start and ed.apps.launch and leaves the screen alone, while
# the player shows the app optimistically and falls back a poll later without
# a word (#351). The REST status is the read that found it — it answers on
# that TV, and a wrong id answers 404 — so a launch that went nowhere can be
# told apart from an app that is merely slow to appear. Four reads over 12 s:
# long enough for a heavy app to come up, so only a launch the TV really
# dropped is reported.
APP_LAUNCH_VERIFY_DELAYS = (3.0, 3.0, 3.0, 3.0)

DELAYED_SOURCE_TIMEOUT = 80
# Timeout for the periodic power probe of a TV we ALREADY believe is off.
# DEFAULT_TIMEOUT (6 s) is longer than SCAN_INTERVAL (5 s), so a TV that has
# left the network cannot possibly be polled within its own interval: every
# single poll overran, and both this integration and Home Assistant core
# logged a warning for it (#248 measured ~5 000 lines/day per sleeping TV).
# A probe that fails in 3 s finishes inside the interval, which removes the
# cause rather than hiding the symptom. The generous timeout is kept for a
# TV believed to be ON, where a slow answer is worth waiting for.
POWER_PROBE_OFF_TIMEOUT = 3.0
# Minimum gap between two slow-update warnings for one entity, and the
# suppressed count is reported with the next one.
SLOW_UPDATE_WARN_INTERVAL = 300.0
KEYHOLD_MAX_DELAY = 5.0
KEYPRESS_DEFAULT_DELAY = 0.5
KEYPRESS_MAX_DELAY = 2.0
KEYPRESS_MIN_DELAY = 0.2
# Delay after KEY_HOME when waking the panel from Art Mode before a source
# switch. 2024 Frames take noticeably longer than the standard key delay to
# leave Art Mode and render the home UI; sending the source key too early makes
# the TV reject it with an on-screen "not available" error (reported by Preston,
# #40). Mirrors the manual "home, wait, source" workaround.
SOURCE_WAKE_DELAY = 1.5
# Seconds between a confirmed Art Mode exit and the switch to the configured
# art exit source: the art app first returns the panel to its last source, and
# a key sent in the middle of that hand-over can be dropped.
ART_EXIT_SOURCE_DELAY = 3
# A go_to_standby heard within this much of the exit means the TV is powering
# off, not changing source. The two events arrive in the TV's own order, so the
# window reaches back before the exit as well as forward through the delay.
ART_EXIT_SOURCE_STANDBY_GRACE = 3.0
# SmartThings source keys whose WebSocket key does exactly the same thing, for
# the fallback in _smartthings_keys. Only exact equivalents belong here:
# ST_MUTE / ST_UNMUTE ask for a STATE while KEY_MUTE toggles, ST_VOL<n> and
# ST_CH<n> set a value no single key expresses, and an ST_VD: source has no key
# at all. ST_HDMI<n> -> KEY_HDMI<n> is handled by pattern alongside this map.
ST_KEY_WS_EQUIVALENT = {
    "ST_TV": "KEY_TV",
    "ST_CHUP": "KEY_CHUP",
    "ST_CHDOWN": "KEY_CHDOWN",
    "ST_VOLUP": "KEY_VOLUP",
    "ST_VOLDOWN": "KEY_VOLDOWN",
}
# How long the TV is given to act on a fallback input key before its input is
# read back. The read is the only way to tell a key that worked from one the
# model ignores: a WebSocket key is fire-and-forget, and KEY_HDMI<n> is NOT in
# docs/Key_codes.md (only the generic KEY_HDMI is), so it cannot be promised.
ST_FALLBACK_VERIFY_DELAY = 2.0
MAX_ST_ERROR_COUNT = 4
# Consecutive authorization failures from SmartThings before we treat the
# device as gone rather than the cloud as flaky, and slow the poll right down.
MAX_ST_AUTH_ERROR_COUNT = 3
# Poll interval (seconds) once SmartThings has refused the device id. A 403 is
# not transient -- the id is wrong until the user reconfigures -- so retrying
# every 5s only burns API quota and stretches the update cycle (#: a repaired
# TV produced 1591 refusals in two hours). Long enough to be harmless, short
# enough that a fix is noticed without a restart.
ST_POLL_AUTH_ERROR_INTERVAL = 300
# SmartThings failures logged at debug only: transient (5xx, rate limit), or
# reported by their own warning and notification (quota, blocked client).
_ST_QUIET_KINDS = (
    StErrorKind.SERVER,
    StErrorKind.RATE_LIMITED,
    StErrorKind.QUOTA,
    StErrorKind.BLOCKED,
)
MEDIA_TYPE_BROWSER = "browser"
MEDIA_TYPE_KEY = "send_key"
MEDIA_TYPE_TEXT = "send_text"
POWER_OFF_DELAY = 20
# A power-on sent this recently is taken as still under way: another one does
# not send KEY_POWER again. On sets where that key toggles power, a turn_on and
# then a select_source sent before the TV read as on switched it back off
# (#515); the source is applied once the TV is on instead.
POWER_ON_REPEAT_GUARD = 30
ST_APP_SEPARATOR = "/"
ST_UPDATE_TIMEOUT = 5

YT_APP_IDS = ("111299001912", "9Ur5IzDKqV.TizenYouTube")
YT_VIDEO_QS = "v"
YT_SVIDEO = "/shorts/"

MAX_CONTROLLED_ENTITY = 4

SUPPORT_SAMSUNGTV_SMART = (
    MediaPlayerEntityFeature.PAUSE
    | MediaPlayerEntityFeature.VOLUME_SET
    | MediaPlayerEntityFeature.VOLUME_STEP
    | MediaPlayerEntityFeature.VOLUME_MUTE
    | MediaPlayerEntityFeature.PREVIOUS_TRACK
    | MediaPlayerEntityFeature.NEXT_TRACK
    | MediaPlayerEntityFeature.SELECT_SOURCE
    | MediaPlayerEntityFeature.TURN_OFF
    | MediaPlayerEntityFeature.TURN_ON
    | MediaPlayerEntityFeature.PLAY
    | MediaPlayerEntityFeature.PLAY_MEDIA
    | MediaPlayerEntityFeature.STOP
)

ST_API_KEY_UPDATE_INTERVAL = timedelta(minutes=30)
OAUTH_TOKEN_REFRESH_BUFFER = 300  # Refresh OAuth token 5 minutes before expiration
SCAN_INTERVAL = timedelta(seconds=5)

# Seconds after a command (source, volume, mute, sound mode) at which the IP
# Control state is read back, so the result shows without waiting for the
# next poll. The second read catches a TV that is slower to switch input.
IP_CONTROL_READBACK_DELAYS = (1.0, 3.0)
# How long a source the user just selected wins over the input the TV reports.
# Home Assistant re-reads the media player right after the service call, and
# the cached IP Control input only changes once the TV has switched (often
# 2 s or more for an HDMI input) and been read back, so without this the
# source would jump back to the previous input meanwhile. If the TV never
# reports the new input in that window, the reported one wins again.
SOURCE_PENDING_GRACE = 10.0
# Phase 2: background poll period for the authoritative Art Mode state via
# IP Control. Cheap LAN call (~50–100 ms over HTTPS:1516); matches the
# SmartThings polling cadence so the art mode switch feels just as
# responsive.
IP_ART_MODE_REFRESH_INTERVAL = timedelta(seconds=5)
# Consecutive IP Control transport failures tolerated before the cached
# art-mode value is considered stale and cleared (TV likely in deep standby
# with port 1516 closed). 3 × 5s = 15s worst-case staleness.
IP_ART_MODE_MAX_FAILURES = 3
# A non-forced art-mode refresh closer than this to the last one is redundant
# and is skipped (seconds). The poll runs on IP_ART_MODE_REFRESH_INTERVAL, so
# in normal operation this never fires; it bounds a caller that asks far too
# often. Measured on a 2022 Frame right after an out-of-band IR wake (#319):
# 90 refreshes in 46 s, one every 0.51 s, against the 9 the timer can produce
# — with the steady state before and after at a clean 5 s, so it is not a
# duplicated timer. The trigger is still unidentified; this caps the cost of
# it and logs each skip so the next capture shows the real rate.
IP_ART_MODE_MIN_INTERVAL = IP_ART_MODE_REFRESH_INTERVAL.total_seconds() * 0.8
# How long after an art_mode_changed broadcast an IP Control reading that
# disagrees with it is taken for lag rather than a conflict (seconds). A 2023
# Frame's getTVStates had not reached "Ambient" 11 s after it broadcast ON; the
# switch gives the panel the same 20 s (ART_MODE_PANEL_CONFLICT_WINDOW).
ART_BROADCAST_GRACE = 20.0
# IP Control Art Mode reads that must contradict the TV's own art_mode_changed
# broadcast, past ART_BROADCAST_GRACE, before that reading is set aside (#466).
IP_ART_CONTRADICTION_READS = 3
# How long device info has to go unanswered, on a TV we do not believe to be
# on, before the set counts as off the network entirely (seconds). A Frame
# displaying artwork is powered up and answers the REST endpoint — the #326
# capture has it reporting PowerState 'standby' and then 'on' right through a
# seven-minute art session — so a set that has stopped answering for this long
# is not showing art, whatever the art channel last announced. 12 poll cycles
# at the default 5 s scan interval: long enough that a brief network hiccup
# does not unsee a real Art Mode, and it clears on the first answered read.
ART_UNREACHABLE_WINDOW = 60.0
# How many times an art-mode activation is written before it is called a
# failure, and how long each attempt's confirmation is waited for afterwards.
#
# A Frame that has just woken swallows its first art-mode write outright and
# answers the second one late. Measured on a QE55LS03D, both on the same
# morning: at 07:00 the single write went out 0.1 s after a get_artmode_status
# that answered in 98 ms, got neither a reply nor a broadcast, and the TV was
# left on its input. Six minutes later the Art Mode switch, which retries, hit
# the same wall on its first write and then got the second one through — the
# art_mode_changed broadcast 6.40 s after the request and the reply itself
# 8.05 s after it, both past _send_art_request's 5 s budget.
#
# So one attempt reports a failure the TV was about to honour, and a write
# whose answer is merely late reads the same as one that was dropped. The
# grace is what tells them apart; the retry is what recovers the dropped one.
# The grace has to clear both measurements above, so 6 s would miss the very
# broadcast it exists for. Between attempts the retry delay serves as the same
# listening window, so only the last attempt pays the full grace.
ART_ON_ATTEMPTS_AFTER_POWER_ON = 3
ART_ON_ATTEMPTS = 2
ART_ON_RETRY_DELAY = 3.0
ART_ON_BROADCAST_GRACE = 10.0
# Device identity (model / firmware) is fetched via IP Control once at startup
# and then re-checked on this cadence, so a firmware upgrade is picked up
# without re-pairing. It is a get-only LAN call and the value rarely changes,
# so a daily refresh is plenty.
IP_DEVICE_INFO_REFRESH_INTERVAL = timedelta(hours=24)

if TYPE_CHECKING:
    from .art_folder_sync import ArtFolderSync

_LOGGER = logging.getLogger(__name__)


class _DeviceLoggerAdapter(logging.LoggerAdapter):
    """Prefix every log line with the TV's host so multi-TV logs can be told apart."""

    def process(self, msg, kwargs):
        return f"[{self.extra['host']}] {msg}", kwargs


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities
) -> None:
    """Set up the Samsung TV from a config entry."""

    # session used by aiohttp
    session = async_get_clientsession(hass)
    local_logo_path = hass.data[DOMAIN].get(LOCAL_LOGO_PATH)
    config = hass.data[DOMAIN][entry.entry_id][DATA_CFG]

    logo_file = hass.config.path(STORAGE_DIR, f"{DOMAIN}_logo_paths")

    def update_token_func(token: str, token_key: str) -> None:
        """Update config entry with the new token."""
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, token_key: token}
        )

    async_add_entities(
        [
            SamsungTVDevice(
                config,
                entry.entry_id,
                hass.data[DOMAIN][entry.entry_id],
                session,
                update_token_func,
                logo_file,
                local_logo_path,
            )
        ],
        True,
    )

    # register services
    platform = entity_platform.current_platform.get()
    platform.async_register_entity_service(
        SERVICE_SELECT_PICTURE_MODE,
        {vol.Required(ATTR_PICTURE_MODE): cv.string},
        "async_select_picture_mode",
    )
    platform.async_register_entity_service(
        SERVICE_START_HUE_SYNC,
        {},
        "async_start_hue_sync",
    )
    platform.async_register_entity_service(
        SERVICE_STOP_HUE_SYNC,
        {},
        "async_stop_hue_sync",
    )

    # Frame Art Extended Services
    platform.async_register_entity_service(
        SERVICE_ART_GET_ARTMODE,
        {},
        "async_art_get_artmode",
        supports_response=SupportsResponse.OPTIONAL,
    )
    platform.async_register_entity_service(
        SERVICE_ART_SET_ARTMODE,
        {vol.Required(ATTR_ENABLED): cv.boolean},
        "async_art_set_artmode",
        supports_response=SupportsResponse.OPTIONAL,
    )
    platform.async_register_entity_service(
        SERVICE_ART_AVAILABLE,
        {vol.Optional(ATTR_CATEGORY_ID): cv.string},
        "async_art_available",
        supports_response=SupportsResponse.OPTIONAL,
    )
    platform.async_register_entity_service(
        SERVICE_ART_GET_CURRENT,
        {},
        "async_art_get_current",
        supports_response=SupportsResponse.OPTIONAL,
    )
    platform.async_register_entity_service(
        SERVICE_ART_IDENTIFY,
        {vol.Optional("force", default=False): cv.boolean},
        "async_art_identify",
        supports_response=SupportsResponse.OPTIONAL,
    )
    platform.async_register_entity_service(
        SERVICE_ART_SELECT_IMAGE,
        {
            vol.Required(ATTR_CONTENT_ID): cv.string,
            vol.Optional(ATTR_CATEGORY_ID): cv.string,
            vol.Optional(ATTR_SHOW, default=True): cv.boolean,
            vol.Optional(ATTR_WAKE, default=True): cv.boolean,
        },
        "async_art_select_image",
        supports_response=SupportsResponse.OPTIONAL,
    )
    platform.async_register_entity_service(
        SERVICE_ART_UPLOAD,
        {
            vol.Required(ATTR_FILE_PATH): cv.string,
            vol.Optional(ATTR_MATTE_ID, default="shadowbox_polar"): cv.string,
            vol.Optional(ATTR_FILE_TYPE, default="jpg"): cv.string,
            vol.Optional(ATTR_SHOW, default=False): cv.boolean,
        },
        "async_art_upload",
        supports_response=SupportsResponse.OPTIONAL,
    )
    platform.async_register_entity_service(
        SERVICE_ART_UPLOAD_BATCH,
        {
            vol.Required("folder"): cv.string,
            vol.Optional(ATTR_MATTE_ID, default="shadowbox_polar"): cv.string,
            vol.Optional("throttle", default=2.0): vol.All(
                vol.Coerce(float), vol.Range(min=0, max=30)
            ),
            vol.Optional("skip_unchanged", default=True): cv.boolean,
            vol.Optional("dedup", default=False): cv.boolean,
        },
        "async_art_upload_batch",
        supports_response=SupportsResponse.OPTIONAL,
    )
    platform.async_register_entity_service(
        SERVICE_ART_FOLDER_SYNC,
        {vol.Optional("redate_existing", default=False): cv.boolean},
        "async_art_folder_sync",
        supports_response=SupportsResponse.OPTIONAL,
    )
    platform.async_register_entity_service(
        SERVICE_ART_DELETE,
        {vol.Required(ATTR_CONTENT_ID): cv.string},
        "async_art_delete",
        supports_response=SupportsResponse.OPTIONAL,
    )
    platform.async_register_entity_service(
        SERVICE_SEND_TEXT,
        {vol.Required(ATTR_TEXT): cv.string},
        "async_send_text",
    )
    platform.async_register_entity_service(
        SERVICE_ART_GET_THUMBNAIL,
        {
            vol.Required(ATTR_CONTENT_ID): cv.string,
            vol.Optional("force_download", default=False): cv.boolean,
        },
        "async_art_get_thumbnail",
        supports_response=SupportsResponse.OPTIONAL,
    )
    platform.async_register_entity_service(
        SERVICE_ART_GET_THUMBNAILS_BATCH,
        {
            vol.Optional(ATTR_CATEGORY_ID): cv.string,
            vol.Optional("favorites_only", default=False): cv.boolean,
            vol.Optional("personal_only", default=False): cv.boolean,
            vol.Optional("force_download", default=False): cv.boolean,
            vol.Optional("cleanup_orphans", default=True): cv.boolean,
        },
        "async_art_get_thumbnails_batch",
        supports_response=SupportsResponse.OPTIONAL,
    )
    platform.async_register_entity_service(
        SERVICE_ART_SET_BRIGHTNESS,
        {
            vol.Required(ATTR_BRIGHTNESS): vol.All(vol.Coerce(int), vol.Range(0, 100)),
            vol.Optional(ATTR_WAKE, default=True): cv.boolean,
        },
        "async_art_set_brightness",
        supports_response=SupportsResponse.OPTIONAL,
    )
    platform.async_register_entity_service(
        SERVICE_ART_GET_BRIGHTNESS,
        {},
        "async_art_get_brightness",
        supports_response=SupportsResponse.OPTIONAL,
    )
    platform.async_register_entity_service(
        SERVICE_ART_SET_COLOR_TEMPERATURE,
        {
            vol.Required(ATTR_COLOR_TEMPERATURE): vol.All(
                vol.Coerce(int), vol.Range(-5, 5)
            ),
            vol.Optional(ATTR_WAKE, default=True): cv.boolean,
        },
        "async_art_set_color_temperature",
        supports_response=SupportsResponse.OPTIONAL,
    )
    platform.async_register_entity_service(
        SERVICE_ART_GET_COLOR_TEMPERATURE,
        {},
        "async_art_get_color_temperature",
        supports_response=SupportsResponse.OPTIONAL,
    )
    platform.async_register_entity_service(
        SERVICE_ART_CHANGE_MATTE,
        {
            vol.Required(ATTR_CONTENT_ID): cv.string,
            vol.Required(ATTR_MATTE_ID): cv.string,
            vol.Optional(ATTR_WAKE, default=True): cv.boolean,
        },
        "async_art_change_matte",
        supports_response=SupportsResponse.OPTIONAL,
    )
    platform.async_register_entity_service(
        SERVICE_ART_SET_PHOTO_FILTER,
        {
            vol.Required(ATTR_CONTENT_ID): cv.string,
            vol.Required(ATTR_FILTER_ID): cv.string,
        },
        "async_art_set_photo_filter",
        supports_response=SupportsResponse.OPTIONAL,
    )
    platform.async_register_entity_service(
        SERVICE_ART_GET_PHOTO_FILTER_LIST,
        {},
        "async_art_get_photo_filter_list",
        supports_response=SupportsResponse.OPTIONAL,
    )
    platform.async_register_entity_service(
        SERVICE_ART_GET_MATTE_LIST,
        {},
        "async_art_get_matte_list",
        supports_response=SupportsResponse.OPTIONAL,
    )
    platform.async_register_entity_service(
        SERVICE_ART_GET_DEVICE_INFO,
        {},
        "async_art_get_device_info",
        supports_response=SupportsResponse.OPTIONAL,
    )
    platform.async_register_entity_service(
        SERVICE_ART_SET_PICTURE_MODE,
        {vol.Required(ATTR_ART_PICTURE_MODE): vol.Coerce(int)},
        "async_art_set_picture_mode",
        supports_response=SupportsResponse.OPTIONAL,
    )
    platform.async_register_entity_service(
        SERVICE_ART_RESTART_APP,
        {
            vol.Optional(ATTR_DELAY, default=3.0): vol.All(
                vol.Coerce(float), vol.Range(min=0, max=60)
            )
        },
        "async_art_restart_app",
        supports_response=SupportsResponse.OPTIONAL,
    )
    platform.async_register_entity_service(
        SERVICE_ART_RECOVER,
        {
            vol.Optional(ATTR_DELAY, default=6.0): vol.All(
                vol.Coerce(float), vol.Range(min=0, max=30)
            )
        },
        "async_art_recover",
        supports_response=SupportsResponse.OPTIONAL,
    )
    platform.async_register_entity_service(
        SERVICE_ART_SET_FAVOURITE,
        {
            vol.Required(ATTR_CONTENT_ID): cv.string,
            vol.Optional(ATTR_STATUS, default="on"): cv.string,
        },
        "async_art_set_favourite",
        supports_response=SupportsResponse.OPTIONAL,
    )
    platform.async_register_entity_service(
        SERVICE_ART_SET_SLIDESHOW,
        {
            # Accept any string: known presets ('3min', '15min', '1h', '12h',
            # '1d', '7d') OR arbitrary integer-coercible values in minutes
            # (e.g. '30', '30min', '180'). Different Frame TV models support
            # different duration sets; the implementation validates the
            # semantic value and falls back to the integer-minutes path for
            # anything not in the preset map.
            vol.Required(ATTR_DURATION): cv.string,
            vol.Optional(ATTR_SHUFFLE, default=True): cv.boolean,
            vol.Optional(ATTR_CATEGORY_ID, default=2): _SLIDESHOW_CATEGORY,
            vol.Optional(ATTR_SUB_CATEGORY_ID): cv.string,
            vol.Optional(ATTR_WAKE, default=True): cv.boolean,
        },
        "async_art_set_slideshow",
        supports_response=SupportsResponse.OPTIONAL,
    )
    platform.async_register_entity_service(
        SERVICE_ART_SET_AUTO_ROTATION,
        {
            # Accept any string: known presets OR arbitrary integer-coercible
            # values in minutes. See art_set_slideshow above for rationale.
            vol.Required(ATTR_DURATION): cv.string,
            vol.Optional(ATTR_SHUFFLE, default=True): cv.boolean,
            vol.Optional(ATTR_CATEGORY_ID, default=2): _SLIDESHOW_CATEGORY,
            vol.Optional(ATTR_SUB_CATEGORY_ID): cv.string,
            vol.Optional(ATTR_WAKE, default=True): cv.boolean,
        },
        "async_art_set_auto_rotation",
        supports_response=SupportsResponse.OPTIONAL,
    )


# Slideshow source: a My Collection number (2/4/8, the historical input) or a
# full Art-app category id such as an Art Store collection ("STORE22_C0013").
_SLIDESHOW_CATEGORY = vol.Any(
    vol.All(vol.Coerce(int), vol.Range(min=1, max=99)),
    vol.All(cv.string, vol.Length(min=1)),
)


_SLIDESHOW_DURATIONS = {
    "off": 0,
    "3min": 3,
    "15min": 15,
    "1h": 60,
    "12h": 720,
    "1d": 1440,
    "7d": 10080,
}


def _slideshow_duration_kept(requested: int, reported) -> int | None:
    """The interval the TV kept instead of ``requested``, if it read one back.

    Only a different NUMBER counts: some models read the slideshow back as
    ``off`` while it rotates, so ``off`` (or anything unparsable) proves
    nothing and returns None, as does a match or a request to stop it.
    """
    if requested <= 0:
        return None
    try:
        value = int(str(reported).strip())
    except (TypeError, ValueError):
        return None
    if value <= 0 or value == requested:
        return None
    return value


def _parse_slideshow_duration(duration) -> int | None:
    """Return a slideshow duration in minutes, or None if it is not one.

    Accepts the presets above, a bare integer ('30', 30) or a minutes string
    ('30min'). 0 / 'off' means stop the slideshow.
    """
    text = str(duration).strip().lower()
    if text in _SLIDESHOW_DURATIONS:
        return _SLIDESHOW_DURATIONS[text]
    if text.endswith("min"):
        text = text[:-3].strip()
    try:
        minutes = int(text)
    except ValueError:
        return None
    return minutes if minutes >= 0 else None


def _get_default_app_info(app_id):
    """Get information for default app."""
    if not app_id:
        return None, None, None

    if app_id in STD_APP_LIST:
        info = STD_APP_LIST[app_id]
        return app_id, info.get("st_app_id"), info.get("logo")

    for info in STD_APP_LIST.values():
        st_app_id = info.get("st_app_id", "")
        if st_app_id == app_id:
            return app_id, None, info.get("logo")
    return None, None, None


class ArtModeSupport(Enum):
    """Define ArtMode support lever."""

    UNSUPPORTED = 0
    PARTIAL = 1
    FULL = 2


# Quick-settings layer of the sound mode (api/mobilebff.py).
SOUND_MODE_LAYER = "s/setting.layer.soundmode"
# media_image_url marker for an app icon fetched from the TV (get.icon),
# served from memory by async_get_media_image.
TV_APP_ICON_URL = "samsungtv-smart-icon://"
# Seconds the running app opened over the quick-settings channel is kept
# while nothing confirms or contradicts it.
LOCAL_APP_LAUNCH_HOLD = 20.0
# Input id in a source-list key: ST_HDMI3 / IP_HDMI3 / KEY_HDMI3 -> HDMI3.
_SOURCE_KEY_ID = re.compile(r"^(?:ST|IP|KEY)_([A-Z]+[0-9]*)$")


class SamsungTVDevice(SamsungTVEntity, MediaPlayerEntity):
    """Representation of a Samsung TV."""

    _attr_device_class = MediaPlayerDeviceClass.TV
    _attr_name = None
    # Keep the last Frame Art service result out of the recorder, as
    # FrameArtSensor does for last_service_result. art_available stores the
    # whole artwork list here (~230 bytes per item: 180 items is ~42 kB), past
    # the recorder's 16 KiB per-state limit — and over that limit the recorder
    # drops ALL of the entity's attributes for that state, not just this one,
    # so source, app and sound mode vanished from history as well. The
    # attribute stays live for templates and cards; it just isn't recorded.
    _unrecorded_attributes = frozenset({"frame_art_last_result"})
    # Folder sync runner (None when the option is off). A class default too,
    # so option updates work on instances built without __init__ (tests).
    _art_folder_sync: ArtFolderSync | None = None
    # Speaker output on which directVolumeControl was refused; see
    # _update_volume_info. None = no refusal on record.
    _ip_volume_refused_output: str | None = None
    # artModeControl getter cache (True = art); set in __init__, see
    # _refresh_ip_art_mode.
    _ip_art_mode: bool | None = None
    # time.monotonic() at which the cached IP art-mode value was asked for;
    # None when it came from powerOff (definitive). See _refresh_ip_art_mode.
    _ip_art_mode_at: float | None = None
    # Whether this TV's IP Control implements the artModeControl getter: None
    # = not known yet, True = it has answered, False = it answered -32601
    # without ever having answered, while nothing suggested art. Reset with the
    # client, like _ip_absolute_volume_supported.
    _ip_art_getter_supported: bool | None = None
    # Until when an app opened locally stays the running app (monotonic).
    _local_app_hold_until: float = 0.0
    # Set once the "KEY_POWER can only toggle Art Mode" warning has been logged
    # for this TV, so turning off a Frame without IP Control or SmartThings
    # says why once per run instead of on every power off (#437).
    _warned_ws_only_frame_power_off: bool = False
    # The app a local launch replaced; stale readings of it are ignored
    # during the hold (see _get_running_app).
    _local_app_replaced: str | None = None
    # The app whose icon the media image shows (see _media_icon_app).
    _last_icon_app: str | None = None
    _ip_art_power_off_at: float | None = None
    _ip_input_source_supported: bool | None = None
    _ip_input_source_context: tuple | None = None
    _external_audio_entity: str | None = None
    _external_audio_unsub: Callable[[], None] | None = None
    _external_audio_entities: tuple[str, ...] = ()
    _external_audio_feedback_cache: tuple[float | None, bool | None] | None = None
    _external_audio_ip_coordinator: Any | None = None
    _external_audio_ip_unsub: Callable[[], None] | None = None
    _rest_app_list: dict[str, str] | None = None
    _rest_app_name: str | None = None
    _rest_app_id: str | None = None
    _rest_app_observed_at: float | None = None
    _rest_app_next_index = 0
    _rest_app_poll_interval = DEFAULT_REST_APP_POLL_INTERVAL
    _rest_app_last_poll: float | None = None
    _report_art_mode_as_off = False

    def __init__(
        self,
        config: dict[str, Any],
        entry_id: str,
        entry_data: dict[str, Any] | None,
        session: ClientSession,
        update_token_func: Callable[[str, str], None],
        logo_file: str,
        local_logo_path: str | None,
    ) -> None:
        """Initialize the Samsung device."""

        super().__init__(config, entry_id)

        self._entry_data = entry_data
        self._entry_id = entry_id
        self._update_token_func = update_token_func
        self._host = config[CONF_HOST]
        self._log = _DeviceLoggerAdapter(_LOGGER, {"host": self._host})

        # Set entity attributes
        self._attr_media_title = None
        self._attr_media_image_url = None
        self._attr_media_image_remotely_accessible = False
        # Tizen app id -> its icon image, fetched from the TV once (get.icon).
        self._tv_app_icons: dict[str, bytes] = {}

        # Assume that the TV is not muted and volume is 0
        self._attr_is_volume_muted = False
        self._attr_volume_level = 0.0

        # Device information from TV, and when it was last read (monotonic).
        self._device_info: dict[str, Any] | None = None
        self._device_info_at: float | None = None
        # When the SmartThings state was last refreshed (monotonic).
        self._st_state_at: float | None = None

        # Save a reference to the imported config
        self._broadcast = config.get(CONF_BROADCAST_ADDRESS)

        # Assume that the TV is in Play mode and state is off
        self._playing = True
        self._state = MediaPlayerState.OFF

        # Mark the end of a shutdown command (need to wait 15 seconds before
        # sending the next command to avoid turning the TV back ON).
        self._started_up = False
        self._end_of_power_off = None
        self._fake_on = None
        self._delayed_set_source = None
        self._delayed_set_source_time = None

        # generic for sources and apps
        self._source = None
        self._running_app = None
        self._yt_app_id = None
        self._app_launch_ignored_logged = False

        # prepare TV lists options
        self._default_source_used = False
        self._source_list = None
        self._dump_apps = True
        self._app_list = None
        self._app_list_st = None
        self._channel_list = None

        # config options reloaded on change
        self._use_st_status: bool = True
        self._use_channel_info: bool = True
        self._use_mute_check: bool = False
        self._show_channel_number: bool = False

        # ws initialization
        ws_name = config.get(CONF_WS_NAME, self._name)
        self._ws = SamsungTVWS(
            host=self._host,
            token=config.get(CONF_TOKEN),
            port=config.get(CONF_PORT, DEFAULT_PORT),
            timeout=config.get(CONF_TIMEOUT, DEFAULT_TIMEOUT),
            key_press_delay=KEYPRESS_DEFAULT_DELAY,
            name=f"{WS_PREFIX} {ws_name}",  # this is the name shown in the TV external device.
        )

        def new_token_callback():
            """Update config entry with the new token."""
            run_callback_threadsafe(
                self.hass.loop, update_token_func, self._ws.token, CONF_TOKEN
            )

        self._ws.register_new_token_callback(new_token_callback)

        def auth_error_callback():
            """Raise the local-token notification when reconnection is paused."""
            run_callback_threadsafe(self.hass.loop, self._notify_local_token_problem)

        def auth_recovered_callback():
            """Clear the local-token notification once authorized again."""
            run_callback_threadsafe(self.hass.loop, self._clear_local_token_problem)

        self._ws.register_auth_error_callback(auth_error_callback)
        self._ws.register_auth_recovered_callback(auth_recovered_callback)

        def ws_port_changed_callback(port):
            """Persist the remote channel's self-healed port (8001<->8002)."""
            run_callback_threadsafe(self.hass.loop, self._persist_ws_port, port)

        self._ws.register_port_changed_callback(ws_port_changed_callback)

        # rest api initialization
        self._rest_api = SamsungTVAsyncRest(
            host=self._host,
            session=session,
            timeout=DEFAULT_TIMEOUT,
            # REST keeps its own learned port, decoupled from CONF_PORT (the
            # WS/token + Art port). On ~2020 Frames REST answers on 8001 while
            # the secure WS/Art channel is on 8002 — sharing one port made the
            # two self-heals overwrite each other forever. Falls back to
            # CONF_PORT for existing installs / single-port TVs.
            port=config.get(CONF_REST_PORT) or config.get(CONF_PORT, DEFAULT_PORT),
        )
        self._rest_api.register_port_callback(self._persist_rest_port)

        # Frame Art API - use shared instance if available, otherwise create new one
        shared_art_api = entry_data.get(DATA_ART_API) if entry_data else None
        if shared_art_api:
            self._art_api = shared_art_api
            self._log.debug("Using shared Frame Art API instance")
            # Disable the old SamsungArt thread in samsungws.py to prevent
            # competing WebSocket connections on the art-app channel.
            # Multiple clients cause the TV to route d2d_service_message
            # responses unpredictably, resulting in art.py timeouts.
            self._ws.disable_art_thread()
        else:
            self._art_api = SamsungTVAsyncArt(
                host=self._host,
                # Art keeps its own learned port, decoupled from CONF_PORT (the
                # remote WS/token port), so the art self-heal never overwrites
                # the remote channel's port. Falls back to CONF_PORT for existing
                # installs / single-port TVs.
                port=config.get(CONF_ART_PORT) or config.get(CONF_PORT, DEFAULT_PORT),
                token=config.get(CONF_TOKEN),
                session=session,
                timeout=DEFAULT_TIMEOUT,
                name=f"{WS_PREFIX} {ws_name} Art",
                supports_get_brightness=config.get(CONF_SUPPORTS_GET_BRIGHTNESS),
                supports_get_color_temperature=config.get(
                    CONF_SUPPORTS_GET_COLOR_TEMPERATURE
                ),
                art_on_non_frame=(entry_data or {})
                .get(DATA_OPTIONS, {})
                .get(CONF_ART_ON_NON_FRAME, False),
            )
        self._art_api.register_capability_callback(self._persist_art_capability)
        self._art_api.register_port_callback(self._persist_art_port)
        self._art_api.register_art_event_callback(self._on_art_transition)
        self._frame_tv_supported: bool | None = None
        self._frame_art_last_result: dict | None = None

        # Phase 2: cached authoritative Art Mode state read via IP Control
        # (artModeControl). Updated by a periodic background task started in
        # async_added_to_hass; consumed (synchronously) by extra_state_attributes
        # to populate art_mode_status without falling back to the device_info
        # PowerState='standby' override or the potentially-stale art_api cache.
        self._ip_control_client: SamsungIPControl | None = None
        # Slow-update warning throttle: last warning time and how many
        # overruns it has stood for since (#248).
        self._slow_update_last_warn: float = 0.0
        self._slow_update_suppressed: int = 0
        self._ip_control_token_cached: str | None = None
        # directVolumeControl is model-dependent. Some Samsung TVs support
        # absolute volume locally, including with an external HDMI/eARC audio
        # device, while others do not. None means "not probed yet".
        self._ip_absolute_volume_supported: bool | None = None
        # Current physical input reported by the shared getTVStates coordinator.
        # Also updated optimistically after a successful local source change.
        self._ip_input_source: str | None = None
        # Content ids whose thumbnail is still being retried in the
        # background after an upload; a failed fetch for one of these is an
        # expected step, not a fault. See _retry_new_thumbnail.
        self._thumbnail_retry_pending: set[str] = set()
        # Last SmartThings input that matched nothing in the source list,
        # so the warning above is logged once per change, not per poll.
        self._last_unmapped_source: str | None = None
        # When the TV's input list was last re-read over quick settings.
        self._qs_sources_refreshed_at = 0.0
        self._ip_art_mode: bool | None = None
        # Consecutive IP Control reads contradicting the art broadcast (#466).
        self._ip_art_contradictions = 0
        # Consecutive transport-failure count; the cache is cleared once it
        # reaches IP_ART_MODE_MAX_FAILURES so a TV that stops answering on
        # port 1516 (deep standby) cannot pin a stale "art mode on" forever.
        self._ip_art_mode_failures = 0
        # Refresh coalescing: one at a time, and a forced request that
        # arrives while one runs is honoured once it finishes.
        self._ip_art_mode_refreshing = False
        self._ip_art_mode_refresh_again = False
        self._ip_art_mode_last_refresh = 0.0
        self._ip_art_mode_refresh_unsub: Callable[[], None] | None = None
        self._ip_art_mode_initial_task: asyncio.Task | None = None
        self._ip_device_info_refresh_unsub: Callable[[], None] | None = None
        self._ip_readback_unsubs: list[Callable[[], None]] = []
        self._pending_source: tuple[str, float] | None = None
        self._qs_readback_client = None
        self._qs_readback_unsub: Callable[[], None] | None = None
        self._ip_device_info_initial_task: asyncio.Task | None = None

        # upnp initialization
        self._upnp = SamsungUPnP(host=self._host, session=session)

        # smartthings initialization
        st_entry_uniqueid: str | None = config.get(CONF_ST_ENTRY_UNIQUE_ID)
        auth_method: str | None = config.get(CONF_AUTH_METHOD)

        # Entries created through the OAuth flow can carry a different
        # auth_method label (e.g. "pat", since the access token doubles as
        # the API key) while still holding a refreshable oauth_token. Treat
        # those as OAuth: their access token expires after 24 hours, and
        # skipping the refresh path kills SmartThings a day later.
        oauth_token = config.get(CONF_OAUTH_TOKEN)
        if (
            auth_method != AUTH_METHOD_OAUTH
            and isinstance(oauth_token, dict)
            and oauth_token.get("refresh_token")
        ):
            auth_method = AUTH_METHOD_OAUTH

        # Store auth method for later use
        self._auth_method = auth_method
        self._st_entry_uniqueid = st_entry_uniqueid

        def api_key_callback() -> str | None:
            """Get current api key - for OAuth, read from entry data after refresh."""
            if self._auth_method == AUTH_METHOD_OAUTH:
                # For OAuth, always read from entry data to get refreshed token
                entry = self.hass.config_entries.async_get_entry(self._entry_id)
                if entry:
                    oauth_token = entry.data.get(CONF_OAUTH_TOKEN)
                    if oauth_token and isinstance(oauth_token, dict):
                        new_token = oauth_token.get("access_token")
                        if new_token and new_token != self._st_api_key:
                            self._log.debug("OAuth token updated from entry data")
                            self._st_api_key = new_token
                            return new_token
                return self._st_api_key
            return self._update_smartthing_token(st_entry_uniqueid, update_token_func)

        self._st = None
        self._st_api_key = config.get(CONF_API_KEY)
        device_id = config.get(CONF_DEVICE_ID)

        # On an OAuth entry, CONF_API_KEY is not a user-supplied PAT: the OAuth
        # flow writes the access token into it (config_flow sets _api_key from
        # token["access_token"]), so it is a SNAPSHOT taken when the entry was
        # created or reconfigured. CONF_OAUTH_TOKEN is the live credential —
        # api_key_callback / _update_smartthing_token keep its access_token
        # refreshed, and Samsung's expire in about a day.
        #
        # Reading the snapshot first therefore broke SmartThings as soon as the
        # token first rotated: the frozen value was used forever after, every
        # cloud call failed on it, and because the client is only built from a
        # key it could not tell was dead, a cold power-on set to SmartThings
        # found no client and did nothing at all (#319 — it worked right after
        # authorising and stopped a day later). Prefer the live token; keep the
        # stored key only as the fallback for an entry whose OAuth token
        # carries no access_token (and for PAT entries, which never get here).
        if auth_method == AUTH_METHOD_OAUTH:
            oauth_token = config.get(CONF_OAUTH_TOKEN)
            oauth_access = (
                oauth_token.get("access_token")
                if isinstance(oauth_token, dict)
                else None
            )
            if oauth_access:
                if self._st_api_key and self._st_api_key != oauth_access:
                    # Expected after any refresh — the snapshot is simply old.
                    self._log.debug(
                        "Stored SmartThings key is an older OAuth snapshot; "
                        "using the current OAuth access token"
                    )
                self._st_api_key = oauth_access
                self._log.debug("Using OAuth access token for SmartThings API")
            elif self._st_api_key:
                self._log.debug(
                    "OAuth is configured but carries no access token; "
                    "falling back to the stored SmartThings key"
                )

        if self._st_api_key and device_id:
            # Use callback for both ST_ENTRY and OAuth methods
            use_callbck: bool = (
                auth_method == AUTH_METHOD_ST_ENTRY and st_entry_uniqueid is not None
            ) or auth_method == AUTH_METHOD_OAUTH
            self._st = SmartThingsTV(
                api_key=self._st_api_key,
                device_id=device_id,
                use_channel_info=True,
                session=session,
                api_key_callback=api_key_callback if use_callbck else None,
                host=self._host,
            )
            # Seed the setPictureMode capability verified on a previous run
            # (learned by verify-and-fallback, persisted in entry.data) and
            # wire the persistence callback so a newly verified capability
            # survives HA restarts.
            self._st.set_verified_picture_mode_capability(
                config.get(CONF_ST_PICTURE_MODE_CAPABILITY)
            )
            self._st.picture_mode_capability_persist_cb = (
                self._persist_st_picture_mode_capability
            )

        # Tell the art channel whether it is the only thing that can report
        # Art Mode. With no IP Control paired and no SmartThings — 2019 Frames
        # in particular run no IP Control server at all — nothing covers it
        # while it is backed off, so its recovery cooldown must not escalate:
        # every extra second is a transition that can be missed (#337). Set
        # here rather than beside the art client because self._st is only
        # decided above. Computed once at setup, which is enough: pairing IP
        # Control or linking SmartThings rewrites the entry and reloads it.
        self._art_api.sole_art_source = (
            not config.get(CONF_IP_CONTROL_TOKEN) and self._st is None
        )

        self._st_error_count = 0
        self._st_auth_error_count = 0
        self._st_account_error: StErrorKind | None = None
        self._st_last_exc = None
        self._st_sources_loaded = False
        # Bumped by every select_picture_mode call, so an older call does not
        # fire its WS-key fallback after a newer one took over.
        self._picture_mode_seq = 0
        # SmartThings poll throttling: the local WebSocket is the primary state
        # source; SmartThings is only polled for cloud-only data at a slower
        # cadence (configurable when ON, a configurable keepalive when OFF).
        self._st_last_poll = 0.0
        self._st_poll_on_interval = DEFAULT_ST_POLL_ON_INTERVAL
        self._st_poll_off_interval = DEFAULT_ST_POLL_OFF_INTERVAL
        # On-interval 0 (#490): a SmartThings read is owed once the TV is on —
        # set while it is off or showing art, cleared by a successful read.
        self._st_on_read_pending = True
        self._st_on_read_failures = 0
        self._ws_was_connected = False
        self._setvolumebyst = False

        # logo control initializzation
        self._local_image_url = LocalImageUrl(local_logo_path)
        self._logo_option = LOGO_OPTION_DEFAULT
        self._logo = Logo(
            logo_option=self._logo_option,
            logo_file_download=logo_file,
            session=session,
        )

        # YouTube cast
        self._cast_api = SamsungCastTube(self._host)

        # update config options for first time
        self._update_config_options(True)

    @Throttle(ST_API_KEY_UPDATE_INTERVAL)
    @callback
    def _update_smartthing_token(
        self, st_unique_id: str, update_token_func: Callable[[str, str], None]
    ) -> str | None:
        """Update the smartthing token when change on native integration.

        Note: For OAuth method, this function should not be called as the token
        is managed by Home Assistant's OAuth flow. The callback is disabled for OAuth.
        """
        # For OAuth, token refresh is handled elsewhere
        if self._auth_method == AUTH_METHOD_OAUTH:
            self._log.debug("OAuth token refresh handled by HA OAuth flow")
            return self._st_api_key

        self._log.debug("Trying to update smartthing access token")
        if not (new_token := get_smartthings_api_key(self.hass, st_unique_id)):
            self._log.warning(
                "Failed to retrieve SmartThings integration access token,"
                " using last available"
            )
            return self._st_api_key

        if new_token != self._st_api_key:
            self._log.info("SmartThings access token updated")
            update_token_func(new_token, CONF_API_KEY)
            self._st_api_key = new_token

        return self._st_api_key

    async def _async_refresh_st_entry_token(self) -> None:
        """Use the SmartThings integration's token, renewed if it expired.

        The token is borrowed from the SmartThings integration, which renews
        it only when it makes a request itself. _update_smartthing_token reads
        it at most every 30 minutes and never renews it, so an expired token
        was kept until the integration happened to renew it. Ask for a renewed
        one before the SmartThings poll and switch to it at once.
        """
        if not self._st_entry_uniqueid:
            return
        new_token = await async_get_smartthings_api_key(
            self.hass, self._st_entry_uniqueid
        )
        if new_token and new_token != self._st_api_key:
            self._log.info("SmartThings access token updated")
            self._update_token_func(new_token, CONF_API_KEY)
            self._st_api_key = new_token
            self._st.set_api_key(new_token)

    async def _async_refresh_oauth_token(self) -> bool:
        """Refresh OAuth token if needed.

        Returns True if token was refreshed or is still valid, False on error.
        """
        if self._auth_method != AUTH_METHOD_OAUTH:
            return True

        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        if not entry:
            self._log.warning("Could not find config entry for OAuth refresh")
            return False

        # Entries that share a refresh token also share this lock. The first
        # refresh propagates the rotated token before releasing it; waiters then
        # adopt that stored token instead of submitting the invalid predecessor.
        lock = get_oauth_refresh_lock(entry)
        async with lock:
            # Double-check after acquiring lock - another entity might have refreshed
            entry = self.hass.config_entries.async_get_entry(self._entry_id)
            if entry:
                oauth_token = entry.data.get(CONF_OAUTH_TOKEN, {})
                expires_at = oauth_token.get("expires_at", 0)
                if expires_at > time.time() + OAUTH_TOKEN_REFRESH_BUFFER:
                    # Token was refreshed by another entity
                    new_token = oauth_token.get("access_token")
                    if new_token and new_token != self._st_api_key:
                        self._log.debug(
                            "Token was refreshed by another entity, using new token"
                        )
                        self._st_api_key = new_token
                        if self._st:
                            self._st._api_key = new_token
                            self._st._st.authenticate(new_token)
                    return True

            set_oauth_refresh_in_progress(self._entry_id, True)
            try:
                return await self._do_oauth_refresh()
            finally:
                set_oauth_refresh_in_progress(self._entry_id, False)

    def _raise_oauth_issue(self) -> None:
        """Surface a Repairs issue when SmartThings OAuth can't be refreshed.

        Uses the issue registry so the alert shows up in
        Settings -> Repairs, is translatable, and is automatically
        cleared once a refresh succeeds again.
        """
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        device_name = entry.title if entry else (self.name or "this Samsung TV")
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            f"oauth_auth_failed_{self._entry_id}",
            is_fixable=False,
            severity=ir.IssueSeverity.ERROR,
            translation_key="oauth_auth_failed",
            translation_placeholders={"device_name": device_name},
        )

    def _clear_oauth_issue(self) -> None:
        """Clear the OAuth Repairs issue once a refresh succeeds."""
        ir.async_delete_issue(self.hass, DOMAIN, f"oauth_auth_failed_{self._entry_id}")

    def _device_title(self) -> str:
        """Human-readable name for this entry, for notifications."""
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        return entry.title if entry else (self.name or "this Samsung TV")

    @callback
    def _notify_local_token_problem(self) -> None:
        """Raise the local-token persistent notification (WS PAT rejected)."""
        notify_token_problem(
            self.hass, self._entry_id, METHOD_LOCAL, self._device_title()
        )

    @callback
    def _clear_local_token_problem(self) -> None:
        """Clear the local-token persistent notification."""
        clear_token_problem(self.hass, self._entry_id, METHOD_LOCAL)

    @callback
    def _notify_ip_control_token_problem(self) -> None:
        """Raise the IP Control persistent notification (token rejected)."""
        notify_token_problem(
            self.hass, self._entry_id, METHOD_IP_CONTROL, self._device_title()
        )

    @callback
    def _clear_ip_control_token_problem(self) -> None:
        """Clear the IP Control persistent notification."""
        clear_token_problem(self.hass, self._entry_id, METHOD_IP_CONTROL)

    @callback
    def _persist_art_capability(self, flag_name: str, value: bool) -> None:
        """Persist a learned Art API get-capability to entry.data.

        Called (on the event loop) by the Art API the first time it determines
        whether the TV supports the dedicated get_brightness /
        get_color_temperature request, so the one-off detection probe is not
        re-paid on every restart. Only writes when the value actually changes.
        """
        key = (
            CONF_SUPPORTS_GET_BRIGHTNESS
            if flag_name == "brightness"
            else CONF_SUPPORTS_GET_COLOR_TEMPERATURE
        )
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        if entry is None or entry.data.get(key) == value:
            return
        self.hass.config_entries.async_update_entry(
            entry, data={**entry.data, key: value}
        )

    def _persist_st_picture_mode_capability(self, capability: str) -> None:
        """Persist the verified setPictureMode capability to entry.data.

        Called (on the event loop) by the SmartThings API after a picture-mode
        change was VERIFIED applied on the panel, so later changes — including
        after an HA restart — try the working capability first (issue #116:
        some TVs answer 200 COMPLETED on one capability without applying it).
        The key is excluded from the reload fingerprint in __init__.py, so this
        write never triggers an integration reload.
        """
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        if entry is None or entry.data.get(CONF_ST_PICTURE_MODE_CAPABILITY) == (
            capability
        ):
            return
        self.hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_ST_PICTURE_MODE_CAPABILITY: capability}
        )

    def _persist_ws_port(self, port: int) -> None:
        """Persist the remote channel's self-healed port to entry.data.

        Stored under CONF_PORT (the remote WS/token port). Called on the event
        loop when the remote channel heals 8001 -> 8002. The Art API persists
        its own port separately (CONF_ART_PORT) so its transient boot-time 8001
        can never overwrite this value.
        """
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        if entry is None or entry.data.get(CONF_PORT) == port:
            return
        # Logged so the runtime port heal is visible in a debug capture — a
        # recurring 8001 -> 8002 write across restarts means something is
        # rewriting CONF_PORT back to 8001 between sessions.
        self._log.info(
            "Persisting WS port for %s: %s -> %s",
            self._host,
            entry.data.get(CONF_PORT),
            port,
        )
        self.hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_PORT: port}
        )

    def _persist_art_port(self, port: int) -> None:
        """Persist the Art API's runtime port fallback to entry.data.

        Stored under CONF_ART_PORT, separate from CONF_PORT, so the Art API's
        self-heal never overwrites the remote channel's port. While a TV boots,
        the art socket can transiently answer on 8001 before the secure 8002 art
        channel is ready; sharing CONF_PORT let that transient value clobber the
        remote channel's 8002 and force an 8001 -> 8002 re-heal on every restart
        (observed on 192.168.1.161).
        """
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        if entry is None or entry.data.get(CONF_ART_PORT) == port:
            return
        self._log.info(
            "Persisting Art port for %s: %s -> %s",
            self._host,
            entry.data.get(CONF_ART_PORT),
            port,
        )
        self.hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_ART_PORT: port}
        )

    def _persist_rest_port(self, port: int) -> None:
        """Persist the REST API's runtime port fallback to entry.data.

        Stored under CONF_REST_PORT, separate from CONF_PORT, so the REST
        self-heal (8001 <-> 8002) does not overwrite the WS/token + Art port.
        On ~2020 Frames the two channels legitimately need different ports;
        sharing one value made each self-heal undo the other's on every reload.
        """
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        if entry is None or entry.data.get(CONF_REST_PORT) == port:
            return
        # Same observability as the WS and Art ports: a stored REST port that
        # keeps changing after startup is the ping-pong regressing (#273).
        self._log.info(
            "Persisting REST port for %s: %s -> %s",
            self._host,
            entry.data.get(CONF_REST_PORT),
            port,
        )
        self.hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_REST_PORT: port}
        )

    async def _do_oauth_refresh(self) -> bool:
        """Perform the actual OAuth token refresh."""
        # Get current entry to check token expiration
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        if not entry:
            self._log.warning("Could not find config entry for OAuth refresh")
            return False

        oauth_token = entry.data.get(CONF_OAUTH_TOKEN)
        if not oauth_token or not isinstance(oauth_token, dict):
            self._log.warning("No OAuth token found in config entry")
            return False

        # Check if refresh_token exists
        if "refresh_token" not in oauth_token:
            self._log.warning(
                "OAuth token does not contain refresh_token - token cannot be refreshed. "
                "Please reconfigure the integration with OAuth."
            )
            self._raise_oauth_issue()
            return False

        expires_at = oauth_token.get("expires_at", 0)
        current_time = time.time()

        # Check if token needs refresh (within buffer period before expiration)
        if expires_at and current_time < (expires_at - OAUTH_TOKEN_REFRESH_BUFFER):
            # Token still valid, no refresh needed. A valid token means any
            # previous invalid_grant condition has been resolved (reauth done).
            set_oauth_token_invalid(self._entry_id, False)
            return True

        # If the refresh token was already rejected (invalid_grant), a reauth
        # flow is pending — don't keep hammering the auth endpoint every cycle.
        if is_oauth_token_invalid(self._entry_id):
            self._log.debug("Skipping OAuth refresh — reauth pending")
            return False

        # Token is expiring or expired
        time_until_expiry = expires_at - current_time if expires_at else 0
        self._log.warning(
            "OAuth token %s (expires in %.0f seconds), attempting refresh",
            "expired" if time_until_expiry <= 0 else "expiring soon",
            time_until_expiry,
        )

        try:
            # Try to get implementation from entry
            implementation = None
            try:
                implementation = await config_entry_oauth2_flow.async_get_config_entry_implementation(
                    self.hass, entry
                )
            except Exception as ex:
                self._log.debug("Could not get implementation from entry: %s", ex)

            # If not found, try to get it directly from available implementations
            if not implementation:
                self._log.debug("Attempting to get OAuth implementation directly")
                try:
                    implementations = (
                        await config_entry_oauth2_flow.async_get_implementations(
                            self.hass, DOMAIN
                        )
                    )
                    if implementations:
                        # Use the first available implementation
                        implementation = list(implementations.values())[0]
                        self._log.debug(
                            "Found OAuth implementation: %s",
                            type(implementation).__name__,
                        )
                except Exception as impl_ex:
                    self._log.debug("Could not get implementations: %s", impl_ex)

            if not implementation:
                self._log.error(
                    "Could not get OAuth implementation - Application Credentials may be missing. "
                    "Go to Settings > Devices & Services > Application Credentials "
                    "and add credentials for Samsung TV Smart, then reconfigure the integration."
                )
                self._raise_oauth_issue()
                return False

            new_token = await implementation.async_refresh_token(oauth_token)

            update_shared_oauth_token(
                self.hass,
                entry,
                oauth_token,
                new_token,
            )

            # Update local api key
            self._st_api_key = new_token["access_token"]

            # Update SmartThingsTV directly (callback is disabled for OAuth)
            if self._st:
                self._st._api_key = self._st_api_key
                self._st._st.authenticate(self._st_api_key)
                self._log.debug("Updated SmartThingsTV with new OAuth token")

            self._log.info(
                "OAuth token refreshed successfully, new expiration in %.0f seconds",
                new_token.get("expires_at", 0) - time.time(),
            )
            self._clear_oauth_issue()
            set_oauth_token_invalid(self._entry_id, False)
            return True

        except Exception as ex:
            if is_invalid_grant_error(ex):
                # Terminal: the refresh token is dead. Trigger reauth and stop
                # retrying (start_oauth_reauth logs + latches the flag) so we
                # don't hammer the SmartThings auth endpoint every cycle.
                start_oauth_reauth(self.hass, self._entry_id)
            else:
                self._log.error(
                    "Failed to refresh OAuth token: %s. "
                    "You may need to reconfigure the integration with OAuth.",
                    ex,
                )
            self._raise_oauth_issue()
            return False

    def _get_ip_control_client(self) -> SamsungIPControl | None:
        """Return a live IP Control client if this entry is paired, else None.

        The token is read live from ``entry.data`` so that pairing or re-pairing
        done via the options flow takes effect immediately, with no reload of
        the integration required.
        """
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        token = entry.data.get(CONF_IP_CONTROL_TOKEN) if entry else None

        if not token or not self._get_option(CONF_ENABLE_IP_CONTROL, True):
            # Unpaired, or IP Control disabled.
            if self._ip_control_client is not None:
                self._ip_control_client = None
                self._ip_control_token_cached = None
            self._ip_absolute_volume_supported = None
            self._ip_art_getter_supported = None
            self._ip_input_source_supported = None
            return None

        port = ip_control_port(entry.data)

        if (
            self._ip_control_client is None
            or self._ip_control_token_cached != token
            or self._ip_control_client.port != port
        ):
            self._ip_control_client = SamsungIPControl(
                self.hass, self._host, port=port, token=token
            )
            self._ip_control_token_cached = token
            self._ip_absolute_volume_supported = None
            self._ip_art_getter_supported = None
            self._ip_input_source_supported = None

        return self._ip_control_client

    def _on_art_transition(self) -> None:
        """Confirm Art Mode via IP immediately on an art-channel transition.

        The IP Control ``getTVStates.pictureMode`` read is the authoritative
        panel state, but it is otherwise only polled every
        ``IP_ART_MODE_REFRESH_INTERVAL`` (5 s). When the async art channel
        broadcasts a transition (art_mode_changed / go_to_standby), refresh the
        IP cache straight away so ``art_mode_status`` — and the switch that
        mirrors it — reflects reality within ~1 s rather than up to 5 s. This
        is what keeps the switch from flapping back after a state change. The
        callback fires from the art receive loop (the event loop), so
        scheduling a task is safe; ``_refresh_ip_art_mode`` no-ops for TVs that
        are not IP-paired.

        On TVs without IP Control, ``art_api.art_mode`` (read directly by
        ``extra_state_attributes``) was just updated by the same event, but
        nothing publishes that change until the next polled update — up to
        ``SCAN_INTERVAL`` (5 s) later, and the Art Mode switch may poll in
        between and read the stale value. Write state immediately so the new
        ``art_mode_status`` is visible right away.
        """
        self._apply_external_audio_feedback()
        self._rest_app_last_poll = None
        self.async_write_ha_state()
        self.hass.async_create_task(self._refresh_ip_art_mode(force=True))
        # Some models (e.g. 2024 Frames where IP Control cannot report the art
        # state and REST PowerState stays "on" in art mode) only learn about an
        # art-mode transition from SmartThings. Since the ST poll is throttled,
        # force it on the next update so entering/leaving Art Mode is reflected
        # within a couple of seconds instead of waiting up to the ST interval.
        if self._st:
            self._st_last_poll = 0.0
            self.async_schedule_update_ha_state(True)

    async def _refresh_ip_art_mode(self, _now=None, *, force: bool = False) -> None:
        """Refresh the cached Art Mode value, at most one at a time.

        Every read here costs two serialized IP Control round-trips
        (powerControl, then artModeControl), so overlapping or near-duplicate
        refreshes crowd out the user-initiated writes that share the host gate
        — which is how a single wake turned into 90 refreshes in 46 s on the
        #319 Frame. One runs at a time; a periodic one that follows another
        too closely is dropped.

        ``force`` is for the two callers whose whole point is immediacy: the
        art-channel transition hook, which exists so the switch reflects a
        transition within ~1 s instead of up to 5 (#326), and the eager read
        at startup. It bypasses the interval but not the in-flight guard; a
        forced request arriving while a refresh runs is replayed once that one
        finishes, so the transition is never answered by a reading taken
        before it.
        """
        if self._ip_art_mode_refreshing:
            if force:
                self._ip_art_mode_refresh_again = True
            self._log.debug(
                "IP Control art-mode refresh for %s already in flight; " "%s",
                self._host,
                "will repeat it after" if force else "skipping this one",
            )
            return
        if not force:
            since = time.monotonic() - self._ip_art_mode_last_refresh
            if since < IP_ART_MODE_MIN_INTERVAL:
                self._log.debug(
                    "IP Control art-mode refresh for %s skipped: the last one "
                    "finished %.2fs ago (minimum %.1fs)",
                    self._host,
                    since,
                    IP_ART_MODE_MIN_INTERVAL,
                )
                return
        self._ip_art_mode_refreshing = True
        try:
            await self._refresh_ip_art_mode_once()
            if self._ip_art_mode_refresh_again:
                # A transition landed mid-read: that reading may predate it.
                self._ip_art_mode_refresh_again = False
                await self._refresh_ip_art_mode_once()
        finally:
            self._ip_art_mode_refreshing = False
            self._ip_art_mode_refresh_again = False
            self._ip_art_mode_last_refresh = time.monotonic()

    async def _refresh_ip_art_mode_once(self) -> None:
        """Read the Art Mode value via IP Control and publish it.

        Called periodically by ``async_track_time_interval`` and once eagerly
        from ``async_added_to_hass`` so the first value is available shortly
        after startup. The cached result is consumed by
        ``extra_state_attributes`` as the authoritative source for
        ``art_mode_status`` when this TV is paired.

        A fresh getTVStates snapshot supplies Art Mode without another request.
        Older snapshots cannot replace a newer direct read or mode-change event.
        Otherwise the power state is read FIRST (powerControl): artModeControl alone
        cannot tell a powered-off TV from one displaying art — it keeps
        answering with the last mode even when the panel is off. powerControl,
        by contrast, reports 'powerOn' while Art Mode is displayed and
        'powerOff' when the TV is really off, so combining both yields a
        cache that is safe to trust unconditionally. This also makes the
        cache independent of the REST device-info ``PowerState``, which 2024+
        Frame models report as 'standby' WHILE actively displaying art.

        The read does not depend on the ``CONF_IP_CONTROL_ART_MODE`` option,
        which gates art-mode WRITES only: 'powerOff' pins the cache to
        ``False`` (overriding a frozen art-channel WebSocket that keeps
        reporting 'on'), otherwise artModeControl is read, cross-checked
        against getTVStates.pictureMode (see async_get_art_mode). Each value
        is stamped with when it was asked for, so an art_mode_changed
        broadcast can be weighed against it (_art_broadcast_overrides);
        a 'powerOff' value is not stamped — nothing overrides it.

        Failure handling:
        - No paired client (no token) → cache cleared to ``None``; the
          attribute falls through to the other (existing) sources.
        - Auth error (``-32010``) → cache cleared to ``None`` and a warning is
          logged so the user knows to re-pair.
        - Any other transport / TLS error → keep the last known value, log at
          debug. Transient unreachability (TV in deep standby briefly closing
          port 1516) should not invalidate a recent reading — but after
          IP_ART_MODE_MAX_FAILURES consecutive failures the cache is cleared
          so a TV that stays unreachable cannot pin a stale value forever.
        """
        client = self._get_ip_control_client()
        if client is None:
            # Un-paired, or the IP Control channel was disabled in options.
            # Disambiguate the two reasons in the logs, drop any cached value
            # and fall through to the other art-mode sources.
            entry = self.hass.config_entries.async_get_entry(self._entry_id)
            has_token = bool(entry and entry.data.get(CONF_IP_CONTROL_TOKEN))
            if not has_token:
                reason = "not paired (no CONF_IP_CONTROL_TOKEN in entry.data)"
            else:
                reason = "IP Control disabled in options (CONF_ENABLE_IP_CONTROL)"
            self._log.debug(
                "IP Control art-mode refresh for %s: %s — skipping",
                self._host,
                reason,
            )
            self._ip_art_mode_failures = 0
            if self._ip_art_mode is not None:
                self._ip_art_mode = None
                self.async_write_ha_state()
            return
        # The artModeControl getter is read whatever "Switch Art Mode over IP
        # Control" says: that option gates the writes (artModeOn/artModeOff),
        # which is where the documented damage came from — before 8.7.7 the
        # option stopped only the getter and users who turned it off still
        # had every toggle written over JSON-RPC. A getter that wedges 'on' is
        # caught by async_get_art_mode's cross-check against pictureMode.
        # Until 8.10.0 the option gated the read too, so with it off (the
        # default) this cache stayed None whenever the TV was on.
        read_at = time.monotonic()
        try:
            shared = self._shared_ip_art_reading()
            if shared is not None:
                value, read_at = shared
                power = "powerOn"
            else:
                power = await client.async_get_power_state()
                if power == "powerOff":
                    # TV is really off — art cannot be displayed. Don't query
                    # artModeControl: it would answer with the last mode.
                    value = False
                elif (
                    self.support_art_mode == ArtModeSupport.UNSUPPORTED
                    or self._ip_art_getter_supported is False
                ):
                    # Not a Frame (this timer runs for every TV), or one whose IP
                    # Control has no art-mode getter: power-only guard, the other
                    # sources decide.
                    value = None
                else:
                    try:
                        value = await client.async_get_art_mode(power_state=power)
                    except SamsungIPControlUnsupportedError as ex:
                        # artModeControl is in the open dispatch map and answers
                        # in art, so a -32601 from a getter that has never
                        # answered on this client means it is missing. Waiting
                        # while art may be on is only a precaution; a getter that
                        # has answered is never switched off by one refusal.
                        if (
                            self._ip_art_getter_supported is None
                            and not self._panel_may_be_ambient()
                        ):
                            self._ip_art_getter_supported = False
                            self._log.debug(
                                "IP Control art-mode getter not available on %s "
                                "(%s); using the other art-mode sources",
                                self._host,
                                ex,
                            )
                        value = None
                    else:
                        self._ip_art_getter_supported = True
        except SamsungIPControlAuthError as ex:
            self._log.warning(
                "IP Control art-mode read for %s: token rejected (%s) — "
                "re-pair via the integration options",
                self._host,
                ex,
            )
            self._notify_ip_control_token_problem()
            self._ip_art_mode_failures = 0
            if self._ip_art_mode is not None:
                self._ip_art_mode = None
                self.async_write_ha_state()
            return
        except SamsungIPControlError as ex:
            self._ip_art_mode_failures += 1
            if (
                self._ip_art_mode_failures >= IP_ART_MODE_MAX_FAILURES
                and self._ip_art_mode is not None
            ):
                self._log.debug(
                    "IP Control art-mode read for %s failed %d times in a row "
                    "(%s); clearing stale cached value (%s)",
                    self._host,
                    self._ip_art_mode_failures,
                    ex,
                    self._ip_art_mode,
                )
                self._ip_art_mode = None
                self.async_write_ha_state()
            elif self._ip_art_mode is None:
                # Nothing cached (cleared above, or never read): there is no
                # "last value" to keep, and "failure 10/3" read as a bug.
                self._log.debug(
                    "IP Control art-mode read for %s failed (%s); no cached "
                    "value (%d failures in a row)",
                    self._host,
                    ex,
                    self._ip_art_mode_failures,
                )
            else:
                self._log.debug(
                    "IP Control art-mode read for %s failed (%s); keeping last "
                    "value (failure %d/%d)",
                    self._host,
                    ex,
                    self._ip_art_mode_failures,
                    IP_ART_MODE_MAX_FAILURES,
                )
            return
        # A successful read means the token is valid again.
        self._ip_art_mode_failures = 0
        self._clear_ip_control_token_problem()
        self._ip_art_mode_at = None if power == "powerOff" else read_at
        self._ip_art_power_off_at = read_at if power == "powerOff" else None
        if value != self._ip_art_mode:
            self._log.debug(
                "IP Control art-mode for %s changed: %s -> %s (writing state)",
                self._host,
                self._ip_art_mode,
                value,
            )
            self._ip_art_mode = value
            self.async_write_ha_state()
        else:
            self._log.debug(
                "IP Control art-mode for %s unchanged (%s)",
                self._host,
                value,
            )
            # Same value, but taken later: it can retire a broadcast that was
            # outranking it (_art_broadcast_overrides), so publish the outcome.
            broadcast = self._latest_art_broadcast()
            if value is not None and broadcast is not None and broadcast[0] != value:
                self.async_write_ha_state()
        await self._check_ip_art_contradiction(client, value, power, read_at)

    def _ip_art_reading_unreliable(self) -> bool:
        """Whether IP Control's Art Mode reading is set aside for this TV."""
        if self.hass is None:
            return False
        data = self.hass.data.get(DOMAIN, {}).get(self._entry_id)
        return bool(isinstance(data, dict) and data.get(DATA_IP_ART_UNRELIABLE))

    async def _check_ip_art_contradiction(
        self, client, value: bool | None, power: str | None, read_at: float
    ) -> None:
        """Set IP Control's Art Mode reading aside once it contradicts the TV.

        On a 2024 Frame (QN55LS03D, firmware 2130) IP Control kept answering
        artModeControl=off and getTVStates input HDMI1 / pictureMode
        Intelligent while the panel showed art. The TV's own Art app knew
        better: switched with the remote, it broadcast art_mode_changed='on',
        art_mode_status read on for the 20 s the broadcast outranks a reading,
        then the IP reading took over again and pinned it at off (#466). With
        IP Control disabled everything was right, but the TV could no longer
        be powered off: KEY_POWER only toggles Art Mode on these sets.

        So the reading is set aside, for this TV until the entry reloads, when
        all of these hold for IP_ART_CONTRADICTION_READS reads in a row:

        - the TV is on (powerControl powerOn) and IP Control reads art off;
        - the latest art_mode_changed broadcast is 'on', older than
          ART_BROADCAST_GRACE, and the Art channel still reads on;
        - IP Control itself refuses pictureModeControl with -32601, which it
          does while art is on the panel (the none-ambient dispatch map), or
          answers "Ambient".

        The last condition keeps a spurious 'on' broadcast from setting aside
        a reading that is right: on a TV really showing an input,
        pictureModeControl answers that input's picture mode. A frozen Art
        channel (#248) broadcasts nothing, so it never gets here. The rest of
        IP Control (power, picture settings) keeps working.
        """
        if power != "powerOn" or value is not False:
            self._ip_art_contradictions = 0
            return
        if self._ip_art_reading_unreliable():
            return
        broadcast = self._latest_art_broadcast()
        art_api = getattr(self, "_art_api", None)
        if not (
            broadcast is not None
            and broadcast[0] is True
            and read_at >= broadcast[1] + ART_BROADCAST_GRACE
            and getattr(art_api, "art_mode", None) is True
        ):
            self._ip_art_contradictions = 0
            return
        self._ip_art_contradictions += 1
        if self._ip_art_contradictions < IP_ART_CONTRADICTION_READS:
            return
        try:
            mode = await client.async_get_picture_mode()
        except SamsungIPControlUnsupportedError as ex:
            corroborated = ex.code == ERROR_METHOD_NOT_FOUND
        except SamsungIPControlError:
            # No answer either way: decide on a later read.
            return
        else:
            corroborated = mode == "Ambient"
        if not corroborated:
            # pictureModeControl reports a real input: IP Control is right and
            # the broadcast was the odd one out.
            self._ip_art_contradictions = 0
            return
        data = self.hass.data.setdefault(DOMAIN, {}).setdefault(self._entry_id, {})
        data[DATA_IP_ART_UNRELIABLE] = True
        self._log.warning(
            "IP Control on %s reports Art Mode off while the TV announced it is "
            "on and refuses picture-mode reads as it does in Art Mode; reading "
            "Art Mode from the Art channel for this TV from now on (IP Control "
            "stays in use for everything else). This lasts until the "
            "integration is reloaded",
            self._host,
        )
        self.async_write_ha_state()

    def _shared_ip_art_reading(self) -> tuple[bool, float] | None:
        if self.hass is None:
            return None
        if self.support_art_mode == ArtModeSupport.UNSUPPORTED:
            return None
        coordinator = self._get_ip_control_state_coordinator()
        if not getattr(coordinator, "last_update_success", False):
            return None
        data = getattr(coordinator, "data", None)
        if not isinstance(data, dict) or data.get("powered_off"):
            return None
        tv = data.get("tv")
        mode = tv.get("pictureMode") if isinstance(tv, dict) else None
        observed_at = data.get("polled_at")
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        interval = (entry.options if entry else {}).get(
            CONF_IP_CONTROL_POLL_INTERVAL, DEFAULT_IP_CONTROL_POLL_INTERVAL
        )
        if (
            not isinstance(mode, str)
            or not mode.strip()
            or mode.strip().casefold() in {"unknown", "unavailable", "none", "null"}
            or type(observed_at) not in (int, float)
            or not 0 <= time.monotonic() - observed_at <= max(30.0, 2 * interval)
        ):
            return None
        if (
            self._ip_art_power_off_at is not None
            and observed_at <= self._ip_art_power_off_at
        ):
            return None
        if self._ip_art_mode_at is not None and observed_at < self._ip_art_mode_at:
            return None
        broadcast = self._latest_art_broadcast()
        if broadcast is not None and observed_at < broadcast[1]:
            return None
        return mode.strip() == "Ambient", observed_at

    async def _refresh_device_information(self, _now=None) -> None:
        """Refresh the TV's model / firmware via IP Control and persist it.

        The model/firmware are first learned at pairing, but the firmware
        version can change after an over-the-air upgrade — and it gates which
        IP Control capabilities a TV exposes. So we re-read it periodically
        (see IP_DEVICE_INFO_REFRESH_INTERVAL) and write the new value back to
        entry.data only when it actually changed. No-ops when the TV isn't
        paired, is disabled, or is unreachable (logged at debug).
        """
        client = self._get_ip_control_client()
        if client is None:
            return
        try:
            info = await client.async_get_device_information()
        except SamsungIPControlError as ex:
            self._log.debug(
                "IP Control getDeviceInformation for %s failed (%s); "
                "keeping last known model/firmware",
                self._host,
                ex,
            )
            return
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        if entry is None:
            return
        updates: dict[str, str] = {}
        if entry.data.get(CONF_IP_CONTROL_MODEL_ID) != info["modelID"]:
            updates[CONF_IP_CONTROL_MODEL_ID] = info["modelID"]
        if entry.data.get(CONF_IP_CONTROL_FW_VERSION) != info["FWVersion"]:
            updates[CONF_IP_CONTROL_FW_VERSION] = info["FWVersion"]
        if not updates:
            return
        self._log.info(
            "IP Control device info for %s updated: %s",
            self._host,
            updates,
        )
        self.hass.config_entries.async_update_entry(
            entry, data={**entry.data, **updates}
        )

    async def async_added_to_hass(self):
        """Set config parameter when add to hass."""
        await super().async_added_to_hass()
        self._attach_external_audio_listener()

        # this will update config options when changed
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, SIGNAL_CONFIG_ENTITY, self._update_config_options
            )
        )
        # The Art Mode switch reports a confirmed exit so the configured art
        # exit source can be applied.
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                f"{SIGNAL_ART_EXITED}_{self._entry_id}",
                self._on_art_exited,
            )
        )
        # The Art Mode switch asks for a second wake when the TV half-woke.
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                f"{SIGNAL_WAKE_NUDGE}_{self._entry_id}",
                self._on_wake_nudge,
            )
        )

        def update_status_callback():
            """Update current TV status.

            Called from the SamsungPing thread, which outlives the event loop
            at shutdown: HA closes the loop and the thread's next tick (1 s)
            still tries to notify, raising "Event loop is closed" as an
            uncaught thread exception in the log. Harmless — nothing is left to
            update — but it wrote a traceback on every stop.
            """
            try:
                run_callback_threadsafe(self.hass.loop, self._status_changed_callback)
            except RuntimeError:
                # Home Assistant is stopping; there is nothing to update.
                pass

        self._ws.register_status_callback(update_status_callback)
        await self.hass.async_add_executor_job(self._ws.start_poll)

        # The remote channel's port heal (8001 -> 8002) happens asynchronously
        # on the socket thread seconds after start_poll() returns, so reading
        # self._ws.port here only ever sees the pre-heal port — the healed port
        # is persisted by register_port_changed_callback -> _persist_ws_port
        # when the flip actually occurs, not from a synchronous read here.

        # Load SmartThings sources if configured
        if self._st:
            self._get_st_sources()

        # Phase 2: start periodic Art Mode poll via IP Control. The
        # _refresh_ip_art_mode method gracefully no-ops when this TV isn't
        # paired (no token), so this is safe to install unconditionally.
        self._log.debug(
            "Phase 2: installing IP Control art-mode refresh timer for %s "
            "(interval=%s)",
            self._host,
            IP_ART_MODE_REFRESH_INTERVAL,
        )
        self._ip_art_mode_refresh_unsub = async_track_time_interval(
            self.hass, self._refresh_ip_art_mode, IP_ART_MODE_REFRESH_INTERVAL
        )
        # Kick off a non-blocking initial read so the value is available
        # well before the first scheduled interval fires. Track the task so
        # it is cancelled if the entity is removed while the (executor-backed,
        # up to ~10s) IP request is still in flight — otherwise it could call
        # async_write_ha_state() on a removed entity.
        self._ip_art_mode_initial_task = self.hass.async_create_task(
            self._refresh_ip_art_mode(force=True)
        )

        # Periodically re-read model/firmware so an OTA firmware upgrade is
        # picked up without re-pairing. No-ops for unpaired TVs.
        self._ip_device_info_refresh_unsub = async_track_time_interval(
            self.hass,
            self._refresh_device_information,
            IP_DEVICE_INFO_REFRESH_INTERVAL,
        )
        self._ip_device_info_initial_task = self.hass.async_create_task(
            self._refresh_device_information()
        )
        # Folder sync (opt-in): start it now that hass is set; the options
        # listener restarts or stops it when the options change.
        self._apply_art_folder_sync()

    async def async_will_remove_from_hass(self):
        """Run when entity will be removed from hass."""
        if self._art_folder_sync is not None:
            self._art_folder_sync.async_stop()
            self._art_folder_sync = None
        if self._external_audio_unsub is not None:
            self._external_audio_unsub()
            self._external_audio_unsub = None
        if self._external_audio_ip_unsub is not None:
            self._external_audio_ip_unsub()
            self._external_audio_ip_unsub = None
        self._external_audio_ip_coordinator = None
        if self._ip_art_mode_initial_task is not None:
            self._ip_art_mode_initial_task.cancel()
            self._ip_art_mode_initial_task = None
        if self._ip_art_mode_refresh_unsub is not None:
            self._ip_art_mode_refresh_unsub()
            self._ip_art_mode_refresh_unsub = None
        if self._ip_device_info_initial_task is not None:
            self._ip_device_info_initial_task.cancel()
            self._ip_device_info_initial_task = None
        if self._ip_device_info_refresh_unsub is not None:
            self._ip_device_info_refresh_unsub()
            self._ip_device_info_refresh_unsub = None
        self._cancel_ip_state_readback()
        if (unsub := getattr(self, "_qs_readback_unsub", None)) is not None:
            unsub()
        self._qs_readback_unsub = None
        self._qs_readback_client = None
        forget_smartthings_access(self.hass, self._entry_id)
        self._ws.unregister_status_callback()
        await self.hass.async_add_executor_job(self._ws.stop_poll)

    @staticmethod
    def _split_app_list(app_list: dict[str, str]) -> list[dict[str, str]]:
        """Split the application list for standard and SmartThings."""
        apps = {}
        apps_st = {}

        for app_name, app_ids in app_list.items():
            try:
                app_id_split = app_ids.split(ST_APP_SEPARATOR, 1)
            except (ValueError, AttributeError):
                _LOGGER.warning(
                    "Invalid ID [%s] for App [%s] will be ignored."
                    " Use integration options to correct the App ID",
                    app_ids,
                    app_name,
                )
                continue

            app_id = app_id_split[0]
            if len(app_id_split) == 1:
                _, st_app_id, _ = _get_default_app_info(app_id)
            else:
                st_app_id = app_id_split[1]

            apps[app_name] = app_id
            apps_st[app_name] = st_app_id or app_id

        return [apps, apps_st]

    def _load_tv_lists(self, first_load=False):
        """Load TV sources, apps and channels."""

        # load sources list
        default_source_used = False
        source_list = self._get_option(CONF_SOURCE_LIST, {})
        if not source_list:
            source_list = DEFAULT_SOURCE_LIST
            default_source_used = True
        self._source_list = source_list
        self._default_source_used = default_source_used

        # load apps list
        app_list = self._get_option(CONF_APP_LIST, {})
        if app_list:
            double_list = self._split_app_list(app_list)
            self._app_list = double_list[0]
            self._app_list_st = double_list[1]
        else:
            # No manual app list → discover the TV's own apps (home-screen
            # tiles over the quick-settings channel, or the legacy WS list).
            # This must be None, not {}, on a live options update too: {} is a
            # built list of "no apps" that blocks _gen_installed_app_list from
            # ever filling it, so emptying the option used to drop every app
            # until the next full load (#398).
            self._app_list = None
            self._app_list_st = None

        # load channels list
        self._channel_list = self._get_option(CONF_CHANNEL_LIST, {})

    @callback
    def _update_config_options(self, first_load=False):
        """Update config options."""
        self._load_tv_lists(first_load)
        self._apply_art_folder_sync()
        rest_apps = self._get_option(CONF_REST_APP_LIST, DEFAULT_REST_APP_LIST)
        if rest_apps != self._rest_app_list:
            self._rest_app_list = dict(rest_apps) if isinstance(rest_apps, dict) else {}
            self._rest_app_name = self._rest_app_id = None
            self._rest_app_observed_at = None
            self._rest_app_next_index = 0
            self._rest_app_last_poll = None
        interval = self._get_option(
            CONF_REST_APP_POLL_INTERVAL, DEFAULT_REST_APP_POLL_INTERVAL
        )
        if interval != self._rest_app_poll_interval:
            self._rest_app_poll_interval = interval
            self._rest_app_last_poll = None
        self._report_art_mode_as_off = self._get_option(
            CONF_REPORT_ART_MODE_AS_OFF, DEFAULT_REPORT_ART_MODE_AS_OFF
        )
        self._use_st_status = self._get_option(CONF_USE_ST_STATUS_INFO, True)
        self._use_channel_info = self._get_option(CONF_USE_ST_CHANNEL_INFO, True)
        self._st_poll_on_interval = clamp_st_poll_on_interval(
            self._get_option(CONF_ST_POLL_ON_INTERVAL, DEFAULT_ST_POLL_ON_INTERVAL)
        )
        self._st_poll_off_interval = clamp_st_poll_off_interval(
            self._get_option(CONF_ST_POLL_OFF_INTERVAL, DEFAULT_ST_POLL_OFF_INTERVAL)
        )
        self._use_mute_check = self._get_option(CONF_USE_MUTE_CHECK, False)
        audio_entity = self._get_option(CONF_EXTERNAL_AUDIO_ENTITY)
        if audio_entity != self._external_audio_entity:
            self._external_audio_entity = audio_entity
            self._external_audio_feedback_cache = None
            self._attr_volume_level = self._attr_is_volume_muted = None
            if not first_load:
                self._attach_external_audio_listener()
        self._show_channel_number = self._get_option(CONF_SHOW_CHANNEL_NR, False)
        self._ws.update_app_list(self._app_list)
        self._ws.set_ping_port(self._get_option(CONF_PING_PORT, 0))

    @callback
    def _status_changed_callback(self):
        """Called when status changed."""
        self._log.debug("status_changed_callback called")
        self.async_schedule_update_ha_state(True)

    def _get_option(self, param, default=None):
        """Get option from entity configuration."""
        if not self._entry_data:
            return default
        # DATA_OPTIONS can be transiently absent from _entry_data during a
        # reload/reconfigure (hass.data is repopulated step by step). Accessing
        # it unconditionally raised `KeyError: 'options'` and crashed callers
        # like the IP art-mode refresh timer ("Task exception was never
        # retrieved"). Fall back to the default instead.
        options = self._entry_data.get(DATA_OPTIONS)
        if not options:
            return default
        option = options.get(param)
        return default if option is None else option

    def _get_device_spec(self, key: str) -> Any | None:
        """Check if a flag exists in latest device info."""
        if not ((info := self._device_info) and (device := info.get("device"))):
            return None
        return device.get(key)

    def _power_off_in_progress(self):
        """Check if a power off request is in progress."""
        return (
            self._end_of_power_off is not None
            and self._end_of_power_off > dt_util.utcnow()
        )

    def _note_ip_volume_unsupported(self, ex: SamsungIPControlError) -> None:
        """Classify a -32601 from directVolumeControl (read or set).

        It means "not available on this TV" only when the TV has never
        answered it on this client and Ambient mode is ruled out: nothing says
        art (_panel_may_be_ambient), and the snapshot shows a real picture
        mode. An unknown snapshot rules nothing out: a Frame woken from
        standby straight into art sends no art_mode_changed ON, and its
        snapshot stays the powered-off one until the next poll; a non-Frame
        with Samsung's Ambient Mode (QN90A, #248) can be woken into it too.
        On a TV without Art Mode only a snapshot still to come counts (no poll
        yet, or the powered-off one): a live reply without pictureMode is as
        good as it gets there. A volume the TV has already reported is not
        taken away by one refusal: the flag would stay False until IP Control
        is reconfigured.
        """
        if (
            self._ip_absolute_volume_supported is True
            or self._panel_may_be_ambient()
            or (
                self._ip_control_panel_art_cached() is None
                and (
                    self.support_art_mode != ArtModeSupport.UNSUPPORTED
                    or self._ip_control_snapshot_pending()
                )
            )
        ):
            self._log.debug(
                "IP Control absolute volume refused, but not ruled out (art or "
                "Ambient mode may be on, the panel state is unknown, or the TV "
                "has already reported it): %s",
                ex,
            )
            return
        self._ip_absolute_volume_supported = False
        self._log.debug(
            "IP Control absolute volume is not available on this TV: %s",
            ex,
        )

    def _attach_external_audio_listener(self) -> None:
        self._attach_external_audio_ip_listener()
        target = self._external_audio_entity
        entities = (
            (target, *self._speaker_output_entity_ids())
            if target
            and target.startswith("media_player.")
            and target != self.entity_id
            else ()
        )
        if (
            entities != self._external_audio_entities
            or self._external_audio_unsub is None
        ):
            if self._external_audio_unsub is not None:
                self._external_audio_unsub()
                self._external_audio_unsub = None
            self._external_audio_entities = entities
            if entities:
                self._external_audio_unsub = async_track_state_change_event(
                    self.hass, entities, self._external_audio_state_changed
                )
        self._apply_external_audio_feedback()

    @callback
    def _external_audio_state_changed(self, _event) -> None:
        before = (self.volume_level, self.is_volume_muted)
        self._apply_external_audio_feedback()
        if self._state == MediaPlayerState.ON and before != (
            self.volume_level,
            self.is_volume_muted,
        ):
            self.async_write_ha_state()

    def _external_audio_feedback(self) -> tuple[float | None, bool | None] | None:
        """None selects TV feedback; (None, None) means receiver feedback is unknown."""
        target = self._external_audio_entity
        if not target or target == self.entity_id:
            return None
        internal = self._speaker_output_is_internal()
        if internal is True:
            return None
        if internal is None:
            return None, None
        state = self.hass.states.get(target)
        attrs = (
            state.attributes
            if state and state.state not in ("unavailable", "unknown", STATE_OFF)
            else {}
        )
        volume = attrs.get("volume_level")
        volume = (
            float(volume)
            if type(volume) in (int, float)
            and math.isfinite(volume)
            and 0 <= volume <= 1
            else None
        )
        mute = attrs.get("is_volume_muted")
        return volume, mute if isinstance(mute, bool) else None

    @property
    def volume_level(self) -> float | None:
        feedback = self._external_audio_feedback_cache
        return feedback[0] if feedback is not None else self._attr_volume_level

    @property
    def is_volume_muted(self) -> bool | None:
        feedback = self._external_audio_feedback_cache
        return feedback[1] if feedback is not None else self._attr_is_volume_muted

    def _apply_external_audio_feedback(self) -> bool:
        feedback = self._external_audio_feedback()
        previous = self._external_audio_feedback_cache
        self._external_audio_feedback_cache = feedback
        if feedback != previous:
            if feedback is None:
                self._attr_volume_level = self._attr_is_volume_muted = None
            else:
                self._attr_volume_level, self._attr_is_volume_muted = feedback
        return feedback is not None

    def _external_audio_ip_entry(self) -> ConfigEntry | None:
        entries = getattr(self.hass, "config_entries", None)
        entry_id = getattr(self, "_entry_id", None)
        entry = entries.async_get_entry(entry_id) if entries and entry_id else None
        if (
            entry is None
            or not entry.data.get(CONF_IP_CONTROL_TOKEN)
            or not entry.options.get(CONF_ENABLE_IP_CONTROL, True)
        ):
            return None
        return entry

    def _attach_external_audio_ip_listener(self) -> None:
        target = self._external_audio_entity
        coordinator = (
            self._get_ip_control_state_coordinator()
            if target
            and target.startswith("media_player.")
            and target != self.entity_id
            and self._external_audio_ip_entry() is not None
            else None
        )
        if coordinator is self._external_audio_ip_coordinator:
            return
        if self._external_audio_ip_unsub is not None:
            self._external_audio_ip_unsub()
            self._external_audio_ip_unsub = None
        self._external_audio_ip_coordinator = coordinator
        if coordinator is not None:
            self._external_audio_ip_unsub = coordinator.async_add_listener(
                self._external_audio_ip_updated
            )
            self._external_audio_ip_updated()

    @callback
    def _external_audio_ip_updated(self) -> None:
        before = (self.volume_level, self.is_volume_muted)
        self._apply_external_audio_feedback()
        if self._state == MediaPlayerState.ON and before != (
            self.volume_level,
            self.is_volume_muted,
        ):
            self.async_write_ha_state()

    def _shared_speaker_is_internal(self) -> bool | None:
        entry = self._external_audio_ip_entry()
        if entry is None:
            return None
        coordinator = self._get_ip_control_state_coordinator()
        if not getattr(coordinator, "last_update_success", False):
            return None
        data = getattr(coordinator, "data", None)
        if not isinstance(data, dict) or data.get("powered_off"):
            return None
        tv = data.get("tv")
        observed_at = data.get("polled_at")
        interval = entry.options.get(
            CONF_IP_CONTROL_POLL_INTERVAL, DEFAULT_IP_CONTROL_POLL_INTERVAL
        )
        if (
            not isinstance(tv, dict)
            or type(observed_at) not in (int, float)
            or not math.isfinite(observed_at)
            or not 0 <= time.monotonic() - observed_at <= max(30.0, 2 * interval)
        ):
            return None
        # Ambient can report internal volume zero while a receiver handles sound.
        if str(tv.get("pictureMode", "")).casefold() == "ambient":
            return None
        value = tv.get("speakerSelect")
        if not isinstance(value, str):
            return None
        value = value.strip().casefold()
        if value == "internal":
            return True
        if value in ("external", "audioout/optical"):
            return False
        return None

    async def _update_volume_info(self):
        """Update the volume info."""
        if self._state != MediaPlayerState.ON:
            return

        if self._apply_external_audio_feedback():
            return

        # Prefer local IP Control when this TV implements directVolumeControl.
        # This is discovered per device rather than inferred from model/year.
        client = self._get_ip_control_client()

        # A TV whose sound goes to an external receiver has no volume of its
        # own to report: measured on an LS03D feeding an AVR, every
        # directVolumeControl read answered -32002 and the TV's own log said
        # "fail to get volume" (speakerSelect external, volume 0 in
        # getTVStates) — every 5 s for as long as that output was selected.
        # Some TVs do report the volume of an eARC soundbar, so this is learnt
        # per output from the refusal, not assumed; a different output is
        # asked again.
        if self._ip_volume_refused_output is not None:
            if self._ip_volume_refused_on_current_output():
                client = None
            else:
                self._ip_volume_refused_output = None

        # directVolumeControl sits in the TV's none-ambient dispatch map, so
        # while pictureMode is "Ambient" (art on a Frame) it answers -32601
        # every time: 45 refused reads in 4 min on a QE32LS03C left in art.
        # Don't ask. The snapshot is getTVStates, read whatever the IP Control
        # art-mode option says, so this holds with that option off too; a
        # fresh art_mode_changed ON counts before the snapshot catches up.
        if client is not None and self._panel_may_be_ambient():
            client = None

        if client is not None and self._ip_absolute_volume_supported is not False:
            try:
                volume = await client.async_get_volume()
            except SamsungIPControlUnsupportedError as ex:
                self._note_ip_volume_unsupported(ex)
            except SamsungIPControlModeLockedError as ex:
                output = self._speaker_output_state()
                if output is not None and self._speaker_output_is_internal() is False:
                    self._ip_volume_refused_output = output
                    self._log.debug(
                        "IP Control absolute volume refused while the sound goes "
                        "to '%s' (%s); the TV cannot report its volume on that "
                        "output — using UPnP, and asking again only once the "
                        "output changes",
                        output,
                        ex,
                    )
                else:
                    self._log.debug(
                        "IP Control absolute-volume read failed (%s); "
                        "falling back to UPnP",
                        ex,
                    )
            except SamsungIPControlError as ex:
                # Network/state errors must not be mistaken for a missing
                # capability. We can retry on the next normal update.
                self._log.debug(
                    "IP Control absolute-volume read failed (%s); "
                    "falling back to UPnP",
                    ex,
                )
            else:
                if self._ip_absolute_volume_supported is not True:
                    self._log.info("IP Control absolute volume detected for this TV")

                self._ip_absolute_volume_supported = True
                self._attr_volume_level = volume / 100
                self._attr_is_volume_muted = await self._upnp.async_get_mute()
                return

        # Existing behaviour for TVs without local absolute-volume support.
        if (volume := await self._upnp.async_get_volume()) is not None:
            self._attr_volume_level = int(volume) / 100
        else:
            self._attr_volume_level = None

        self._attr_is_volume_muted = await self._upnp.async_get_mute()

    def _get_external_entity_status(self):
        """Get status from external binary sensor."""
        if not (ext_entity := self._get_option(CONF_EXT_POWER_ENTITY)):
            return True
        return not self.hass.states.is_state(ext_entity, STATE_OFF)

    async def _check_status(self):
        """Check TV status with WS and others method to check power status."""

        if self._get_device_spec("PowerState") is not None:
            self._log.debug("Checking if TV %s is on using device info", self._host)
            # Ensure we get an updated value. A TV we already believe to be off
            # gets the short probe timeout so this poll still fits inside the
            # scan interval; one believed on keeps the full timeout.
            probe_timeout = (
                None if self._state == MediaPlayerState.ON else POWER_PROBE_OFF_TIMEOUT
            )
            info = await self._async_load_device_info(force=True, timeout=probe_timeout)
            return info is not None and info["device"]["PowerState"] == "on"

        result = self._ws.is_connected
        if result and self._st:
            if (
                self._st.state == STStatus.STATE_OFF
                and self._st.prev_state != STStatus.STATE_OFF
                and self._state == MediaPlayerState.ON
                and self._use_st_status
            ):
                result = False

        if result:
            result = self._get_external_entity_status()

        if result:
            if self._ws.artmode_status in (ArtModeStatus.On, ArtModeStatus.Unavailable):
                result = False

        return result

    @callback
    def _resolve_app_name(self, app_id: str) -> str | None:
        """Resolve a SmartThings/Tizen app ID to a human-readable name."""
        # 1. Check configured ST apps (reverse: name -> st_id)
        if self._app_list_st:
            for name, st_id in self._app_list_st.items():
                if st_id == app_id:
                    return name

        # 2. Check configured apps by Tizen ID
        if self._app_list:
            for name, tizen_id in self._app_list.items():
                if tizen_id == app_id:
                    return name

        # 3. Check WS installed apps directly
        installed = self._ws.installed_app
        if installed:
            if app_id in installed:
                return installed[app_id].app_name
            for app in installed.values():
                if app.app_id == app_id:
                    return app.app_name

        # 4. Resolve via STD_APP_LIST: st_app_id -> tizen_id -> installed name
        for tizen_id, info in STD_APP_LIST.items():
            if info.get("st_app_id") == app_id or tizen_id == app_id:
                if installed and tizen_id in installed:
                    return installed[tizen_id].app_name
                # Use hardcoded name from STD_APP_LIST as fallback
                if info.get("name"):
                    return info["name"]
                return None

        self._log.debug(
            "App '%s' not found in any app list (configured=%d, installed=%d)",
            app_id,
            len(self._app_list) if self._app_list else 0,
            len(installed) if installed else 0,
        )
        # Last resort: clean up the SmartThings/Tizen ID into a readable name
        # e.g. "SKCwdZ5Hxp.swisscombluetv" -> "Swisscom Blue TV"
        # e.g. "HEPsqFNie0.tvplusstandalone" -> "TV Plus"
        return self._clean_app_id(app_id)

    @staticmethod
    def _clean_app_id(app_id: str) -> str:
        """Convert a raw SmartThings/Tizen app ID to a human-readable name.

        Examples:
            SKCwdZ5Hxp.swisscombluetv -> Swisscom Blue TV
            HEPsqFNie0.tvplusstandalone -> TV Plus
            org.tizen.netflix-app -> Netflix
        """
        import re

        # Take the part after the last dot
        name = app_id.rsplit(".", 1)[-1] if "." in app_id else app_id
        # Remove common suffixes
        for suffix in ("standalone", "-app", "app", "Launcher2"):
            if name.lower().endswith(suffix.lower()) and len(name) > len(suffix):
                name = name[: -len(suffix)]
        # Remove Tizen prefix
        if name.lower().startswith("tizen"):
            name = name[5:]
        # Insert spaces before uppercase letters (camelCase)
        name = re.sub(r"([a-z])([A-Z])", r"\1 \2", name)
        # Replace hyphens and underscores with spaces
        name = name.replace("-", " ").replace("_", " ")
        # Split known words that may be concatenated in lowercase
        _KNOWN_WORDS = {
            "tv": "TV",
            "plus": "Plus",
            "blue": "Blue",
            "swisscom": "Swisscom",
            "netflix": "Netflix",
            "youtube": "YouTube",
            "spotify": "Spotify",
            "disney": "Disney",
            "prime": "Prime",
            "video": "Video",
            "apple": "Apple",
            "amazon": "Amazon",
            "plex": "Plex",
            "hbo": "HBO",
            "hulu": "Hulu",
            "dazn": "DAZN",
        }
        # Try to split concatenated lowercase words
        result = name
        lower = name.lower().strip()
        if " " not in lower and len(lower) > 3:
            # Greedy match from known words
            remaining = lower
            parts = []
            while remaining:
                matched = False
                for word in sorted(_KNOWN_WORDS, key=len, reverse=True):
                    if remaining.startswith(word):
                        parts.append(_KNOWN_WORDS[word])
                        remaining = remaining[len(word) :]
                        matched = True
                        break
                if not matched:
                    parts.append(remaining.title())
                    break
            if parts:
                result = " ".join(parts)
            else:
                result = name.strip().title()
        else:
            result = name.strip().title()
        return result

    def _get_running_app(self):
        """Retrieve name of running apps."""

        st_running_app = None
        running_before = self._running_app
        holding = (
            running_before not in (None, DEFAULT_APP)
            and time.monotonic() < self._local_app_hold_until
        )
        # While an app opened locally is held, a reading that the app it
        # replaced is still running is the last scan's, not news: the scan runs
        # every ~9 s, and taking it put YouTube back on the card 75 ms after
        # CANAL+ was opened, for 14 s. Any other app still wins at once.
        replaced = self._local_app_replaced if holding else None
        if self._app_list is not None:
            for app, app_id in self._app_list.items():
                if app_running := self._ws.is_app_running(app_id):
                    if app == replaced and app != running_before:
                        continue
                    if self._rest_app_id not in (None, app_id):
                        # Only a newer native reading can displace a REST result.
                        max_age = (
                            time.monotonic() - self._rest_app_observed_at
                            if self._rest_app_observed_at is not None
                            else self._rest_app_poll_interval
                        )
                        if self._ws.is_app_running(app_id, max_age=max_age) is True:
                            self._rest_app_name = self._rest_app_id = None
                            self._rest_app_observed_at = None
                    self._running_app = app
                    return
                if app_running is False:
                    continue
                if self._st and self._st.channel_name != "":
                    st_app_id = self._app_list_st.get(app, "")
                    if st_app_id == self._st.channel_name and app != replaced:
                        st_running_app = app

        if st_running_app is None and holding:
            # Just opened over the quick-settings channel: the app's own status
            # takes a scan or two to say it is running, and SmartThings lags
            # further (it still named TV Plus 30 s later). Without this hold the
            # card fell back to TV/HDMI 2 s after the launch.
            self._running_app = running_before
            return

        self._running_app = st_running_app or DEFAULT_APP

    async def _async_update_rest_app_status(self) -> None:
        apps = (
            self._rest_app_list
            if self._rest_app_list is not None
            else DEFAULT_REST_APP_LIST
        )
        if (
            not apps
            or self._state != MediaPlayerState.ON
            or self._power_off_in_progress()
        ):
            self._rest_app_name = self._rest_app_id = None
            self._rest_app_observed_at = None
            self._rest_app_last_poll = None
            return

        native_apps = self._app_list or {}
        native_ids = set(native_apps.values())
        replaced_id = (
            native_apps.get(self._local_app_replaced)
            if self._running_app not in (None, DEFAULT_APP)
            and time.monotonic() < self._local_app_hold_until
            else None
        )
        # Leave known apps to the existing tracker, including its launch hold.
        entries = [
            (name, app_id)
            for name, app_id in apps.items()
            if app_id != replaced_id
            and not (
                app_id in native_ids
                and self._ws.is_app_running(
                    app_id, max_age=self._rest_app_poll_interval
                )
                is not None
            )
        ]
        if self._rest_app_id not in {app_id for _, app_id in entries}:
            self._rest_app_name = self._rest_app_id = None
            self._rest_app_observed_at = None
        if not entries:
            self._rest_app_last_poll = None
            return

        now = time.monotonic()
        if (
            self._rest_app_last_poll is not None
            and 0 <= now - self._rest_app_last_poll < self._rest_app_poll_interval
        ):
            return
        self._rest_app_last_poll = now
        start = self._rest_app_next_index % len(entries)
        found_name = found_id = None
        try:
            async with asyncio.timeout(REST_APP_STATUS_TIMEOUT):
                for offset in range(len(entries)):
                    index = (start + offset) % len(entries)
                    name, app_id = entries[index]
                    # Advance before awaiting so one timeout doesn't starve the other apps.
                    self._rest_app_next_index = (index + 1) % len(entries)
                    try:
                        status = await self._rest_api.async_rest_app_status(app_id)
                    except (
                        ClientConnectionError,
                        ClientResponseError,
                        HttpApiError,
                        ResponseError,
                        ValueError,
                    ) as ex:
                        self._log.debug("REST app status unavailable: %r", ex)
                        continue
                    if (
                        isinstance(status, dict)
                        and status.get("id") == app_id
                        and status.get("visible") is True
                    ):
                        found_name, found_id = name, app_id
                        return
        except asyncio.TimeoutError:
            self._log.debug("REST app status polling budget expired")
        finally:
            self._rest_app_name, self._rest_app_id = found_name, found_id
            self._rest_app_observed_at = (
                time.monotonic() if found_id is not None else None
            )

    def _resolve_source_by_id(self, source_id: str) -> tuple[str, str] | None:
        """Resolve a technical source ID to (display_name, source_key).

        Allows automations to use either the display name (e.g. "Home cinéma")
        or the technical ID (e.g. "HDMI3") when selecting a source.
        """
        if not self._source_list:
            return None
        # source_list is {display_name: source_key}, e.g.
        # {"Home cinéma": "ST_HDMI3"}, {"PlayStation": "IP_HDMI2"} or
        # {"CINEMA 60": "KEY_HDMI3"}: a source switched by remote key (the
        # cloud-free choice on a Frame) must map back to its name too, or
        # media_player.source shows the quick-settings reading instead, which
        # only refreshes at the IP Control interval.
        source_keys = tuple(f"{prefix}{source_id}" for prefix in ("ST_", "IP_", "KEY_"))
        for display_name, source_key in self._source_list.items():
            if source_key in source_keys:
                return (display_name, source_key)
        # Also check for TV variant (dtv, digitalTv -> ST_TV / KEY_TV)
        if source_id.upper() in ["DTV", "DIGITALTV", "TV"]:
            for display_name, source_key in self._source_list.items():
                if source_key in ("ST_TV", "KEY_TV"):
                    return (display_name, source_key)
        return None

    def _offers_local_inputs(self) -> bool:
        """True when the TV's own input list fills in for an empty Source list.

        Only where nothing else names the inputs: no Source list option, and no
        SmartThings, whose discovery fills the list on its own. A Frame is
        left out as well. Its inputs were not measured for this, and a Frame
        2024 renames one through CEC while it is in use ("CINEMA 60" became
        "Périphérique externe avec CINEMA 60" once the receiver was on), so the
        name offered would change under an automation.
        """
        if getattr(self, "_st", None) or not getattr(
            self, "_default_source_used", False
        ):
            return False
        return self.support_art_mode == ArtModeSupport.UNSUPPORTED

    def _sync_local_input_sources(self) -> None:
        """Offer the inputs the TV lists, under the names the TV gives them.

        A 2023 S90C (QE65S90C) with no Source list and no SmartThings listed
        TV, HDMI2 as "PC" and HDMI4 as "Apple TV" on its quick-settings
        channel, and the source list was TV, HDMI and the apps: no "PC", and
        the one "Apple TV" was the app of that title. A name outside the
        Source list falls through to the app list, so selecting it opened the
        app, while the current source read "Apple TV" for the box on HDMI4.

        Each HDMI input the TV lists joins the default list. Only connected
        inputs are listed (HDMI1 and HDMI3, with nothing plugged in, were
        not), so the list follows the TV as it is re-read. An input whose
        title is already taken, by an app above all, gets its port added
        ("Apple TV (HDMI4)"): the app keeps the name that opened it before.

        The key decides the fallback when the quick-settings switch is
        refused: inputSourceControl where IP Control is paired (it set and
        read back HDMI3 and HDMI4 on that TV), the remote key otherwise.
        """
        if not self._offers_local_inputs():
            if getattr(self, "_local_inputs_listed", False):
                # Found to be a Frame after its inputs were listed (the art
                # channel reports late at startup): back to the default list.
                self._local_inputs_listed = False
                if self._default_source_used and not self._st:
                    self._source_list = dict(DEFAULT_SOURCE_LIST)
            return
        client = self._quick_settings()
        if client is None or not client.sources:
            # Channel closed (standby), or just reopened and not answered yet:
            # the client has dropped its inputs. Keep offering the last ones
            # read. The TV itself is always listed, so an empty list is never
            # "nothing plugged in".
            return
        if not client.apps:
            # The inputs are listed before the apps are (get.extsources is
            # sent before get.apptiles), and an input sharing an app's title
            # takes the port as a suffix. Offered now, "Apple TV" would be the
            # input and turn into the app, with the input renamed, once the
            # apps arrive. The apps come from this connection or the cache.
            return
        prefix = "KEY"
        if (
            self._get_ip_control_client() is not None
            and getattr(self, "_ip_input_source_supported", None) is not False
        ):
            prefix = "IP"
        source_list = dict(DEFAULT_SOURCE_LIST)
        taken = {
            str(name).casefold()
            for names in (source_list, self._app_list, self._channel_list)
            for name in names or ()
        }
        for title, short_id in client.hdmi_inputs():
            name = title.strip() or short_id
            if name.casefold() in taken:
                name = f"{name} ({short_id})"
            if name.casefold() in taken:
                continue
            taken.add(name.casefold())
            source_list[name] = f"{prefix}_{short_id}"
        if source_list != self._source_list:
            self._log.debug("Sources from the TV's input list: %s", source_list)
            self._source_list = source_list
        self._local_inputs_listed = True

    def _get_st_sources(self):
        # A manually configured source list must always have priority
        custom_source_list = self._get_option(CONF_SOURCE_LIST, {})
        if custom_source_list:
            self._log.debug(
                "Samsung TV: using custom source list: %s",
                custom_source_list,
            )
            self._source_list = custom_source_list
            self._default_source_used = False
            return

        if not self._st:
            self._log.debug("SmartThings not configured, _get_st_sources not executed")
            return

        st_source_list = {}
        source_list = self._st.source_list
        self._log.debug(
            "Samsung TV: _get_st_sources called, st.source_list=%s (type=%s)",
            source_list,
            type(source_list).__name__,
        )
        if not source_list:
            return

        # source_list is a dict {source_id: source_name}
        # e.g. {"digitalTv": "digitalTv", "HDMI1": "PlayStation", "HDMI2": "HDMI2"}
        for source_id, source_name in source_list.items():
            try:
                is_tv = source_id.upper() in ["DIGITALTV", "TV", "DTV"]
                is_hdmi = source_id.startswith("HDMI")
                if is_tv or is_hdmi:
                    input_type = "ST_TV" if is_tv else "ST_" + source_id
                    if input_type in st_source_list.values():
                        continue

                    # Use custom name from map, or fall back to source_id
                    name = source_name if source_name != source_id else ""
                    st_source_list[name or source_id] = input_type

            except Exception:  # pylint: disable=broad-except
                pass

        if len(st_source_list) > 0:
            self._log.info(
                "Samsung TV: loaded sources list from SmartThings: %s",
                str(st_source_list),
            )
            self._source_list = st_source_list
            self._default_source_used = False

    def _gen_installed_app_list(self):
        """Get apps installed on TV."""

        if self._dump_apps:
            self._dump_apps = self._get_option(CONF_DUMP_APPS, False)

        if not (self._app_list is None or self._dump_apps):
            return

        app_list = self._ws.installed_app or self._local_installed_apps()
        if not app_list:
            return

        app_load_method = AppLoadMethod(
            self._get_option(CONF_APP_LOAD_METHOD, AppLoadMethod.All.value)
        )

        # app_list is a list of dict
        filtered_app_list = {}
        filtered_app_list_st = {}
        dump_app_list = {}
        for app in app_list.values():
            try:
                app_name = app.app_name
                app_id = app.app_id
                def_app_id, st_app_id, _ = _get_default_app_info(app_id)
                # app_list is automatically created only with apps in hard coded short
                # list (STD_APP_LIST). Other available apps are dumped in a file that
                # can be used to create a custom list.
                # This is to avoid unuseful long list that can impact performance
                if app_load_method != AppLoadMethod.NotLoad:
                    if def_app_id or app_load_method == AppLoadMethod.All:
                        filtered_app_list[app_name] = app_id
                        filtered_app_list_st[app_name] = st_app_id or app_id

                dump_app_list[app_name] = (
                    app_id + ST_APP_SEPARATOR + st_app_id if st_app_id else app_id
                )

            except Exception:  # pylint: disable=broad-except
                pass

        if self._app_list is None:
            self._app_list = filtered_app_list
            self._app_list_st = filtered_app_list_st
            if not self._ws.installed_app:
                # Built from the home-screen tiles: hand it to the remote
                # channel too, whose running-app scan reads the status of the
                # listed apps. Without it nothing was scanned, and a minute
                # after opening Swisscom blue TV the player still said TV/HDMI.
                self._ws.update_app_list(self._app_list)

        if self._dump_apps:
            self._log.info(
                "List of available apps for SamsungTV %s: %s",
                self._host,
                dump_app_list,
            )
            self._dump_apps = False

    def _get_ip_control_state_coordinator(self):
        """Return the shared getTVStates coordinator created by sensor.py."""
        return (
            self.hass.data.get(DOMAIN, {})
            .get(self._entry_id, {})
            .get(DATA_IP_CONTROL_STATE_COORDINATOR)
        )

    def _cancel_ip_state_readback(self) -> None:
        """Drop the read-backs still pending from an earlier command."""
        unsubs = getattr(self, "_ip_readback_unsubs", None)
        while unsubs:
            unsubs.pop()()

    @callback
    def _schedule_ip_state_readback(self) -> None:
        """Read the IP Control state back shortly after a command.

        The command's effect (input, volume, mute, sound mode) otherwise shows
        only at the next poll, up to a full IP Control interval later, and the
        media player recomputes its source at its own next update after that.
        A burst of commands keeps only the read-backs of the last one. Nothing
        is scheduled while the TV is off or IP Control is not active.
        """
        if getattr(self, "_state", None) != MediaPlayerState.ON:
            return
        if getattr(self, "hass", None) is None or not getattr(self, "_entry_id", None):
            return
        if self._get_ip_control_client() is None:
            return
        if self._get_ip_control_state_coordinator() is None:
            return
        self._cancel_ip_state_readback()
        if not hasattr(self, "_ip_readback_unsubs"):
            self._ip_readback_unsubs = []
        for delay in IP_CONTROL_READBACK_DELAYS:
            self._ip_readback_unsubs.append(
                async_call_later(self.hass, delay, self._async_ip_state_readback)
            )

    def _attach_quick_settings_readback(self) -> None:
        """Follow the quick-settings channel's pushes with an IP Control read.

        The TV pushes a quick-settings update within a second when a setting
        changes, an input switch included (the picture modes it offers
        change), but the push does not say which input is now active. Reading
        IP Control back after it shows a change made with the remote in 1 to
        3 s instead of at the next poll. The channel is created by the select
        platform, possibly after this entity, so this runs at each update and
        re-attaches when the client changes (reload, reconfigure).
        """
        client = self._quick_settings_client()
        if client is getattr(self, "_qs_readback_client", None):
            return
        if (unsub := getattr(self, "_qs_readback_unsub", None)) is not None:
            unsub()
        self._qs_readback_unsub = None
        self._qs_readback_client = client
        if client is not None:
            self._qs_readback_unsub = client.add_listener(self._quick_settings_pushed)

    @callback
    def _quick_settings_pushed(self) -> None:
        """The quick-settings channel reported a change: read IP Control."""
        self._schedule_ip_state_readback()

    async def _async_ip_state_readback(self, _now=None) -> None:
        """Refresh the IP Control state and show the result right away."""
        coordinator = self._get_ip_control_state_coordinator()
        if coordinator is None:
            return
        await coordinator.async_request_refresh()
        if self.hass is not None and self.entity_id:
            self.async_write_ha_state()

    def _ip_control_panel_art_cached(self) -> bool | None:
        """Tri-state art state from the cached getTVStates snapshot.

        True when the panel reports pictureMode 'Ambient' (art is on screen),
        False when it reports any other picture mode (a real input), and None
        when it cannot be told — no coordinator, no snapshot yet, or the TV is
        powered off (a sleeping panel can't be read). Cached only: reads the IP
        Control state coordinator's last poll, never issues a request, so it is
        safe from a sync property. Independent of the art-mode option — this is
        getTVStates, not the wedge-prone artModeControl flag.
        """
        if self._ip_art_reading_unreliable():
            # This TV's getTVStates does not show art (#466).
            return None
        coordinator = self._get_ip_control_state_coordinator()
        data = getattr(coordinator, "data", None)
        if not isinstance(data, dict) or data.get("powered_off"):
            return None
        tv_states = data.get("tv")
        if not isinstance(tv_states, dict):
            return None
        mode = tv_states.get("pictureMode")
        if not isinstance(mode, str) or not mode:
            return None
        return mode == "Ambient"

    def _ip_control_snapshot_pending(self) -> bool:
        """Whether the getTVStates snapshot is still to come.

        No poll yet since startup, or the powered-off snapshot, which the
        coordinator also returns on a transport error: the next poll replaces
        it. Not pending without a coordinator: then no snapshot will come.
        """
        coordinator = self._get_ip_control_state_coordinator()
        if coordinator is None:
            return False
        data = getattr(coordinator, "data", None)
        return not isinstance(data, dict) or bool(data.get("powered_off"))

    def _ip_control_ambient_mode_active(self) -> bool:
        """Return whether the shared IP Control snapshot reports Ambient mode."""
        return self._ip_control_panel_art_cached() is True

    def _panel_may_be_ambient(self) -> bool:
        """Whether something says the panel is, or may already be, in art.

        directVolumeControl sits in the TV's none-ambient dispatch map: while
        the panel shows art it answers -32601 every time. The getTVStates
        snapshot alone is a poor witness of art: it is up to 10 s old, trails
        the art_mode_changed broadcast, and after a standby it is the
        powered-off one until the next poll. On an LS03D woken into art, a
        volume read 0.48 s after the broadcast got -32601 before the snapshot
        read Ambient, and absolute volume was switched off for the rest of the
        session. So any of these counts: the snapshot reads Ambient, the
        artModeControl getter (open dispatch map, it answers in art) reads
        art, or a broadcast ON was heard less than ART_BROADCAST_GRACE ago.
        """
        if self._ip_control_ambient_mode_active() or self._ip_art_mode is True:
            return True
        return self._art_broadcast_overrides(time.monotonic()) is True

    def _get_ip_control_input_source(self) -> str | None:
        """Return the latest physical input from the shared IP Control snapshot."""
        # Do not consume a stale coordinator/cache after IP Control was disabled
        # or unpaired in Reconfigure.
        if self._get_ip_control_client() is None:
            self._ip_input_source = None
            return None

        coordinator = self._get_ip_control_state_coordinator()
        data = getattr(coordinator, "data", None)
        if isinstance(data, dict) and not data.get("powered_off"):
            tv_states = data.get("tv")
            if isinstance(tv_states, dict):
                value = tv_states.get("inputSource")
                if isinstance(value, str) and value:
                    self._ip_input_source = value

        return self._ip_input_source

    def _get_ip_control_picture_mode(self) -> str | None:
        """Return the panel's picture mode from the shared IP Control snapshot.

        "Ambient" is a Frame showing art, not a picture mode anyone selects,
        so it is not reported here.
        """
        if self._get_ip_control_client() is None:
            return None

        coordinator = self._get_ip_control_state_coordinator()
        data = getattr(coordinator, "data", None)
        if not isinstance(data, dict) or data.get("powered_off"):
            return None
        tv_states = data.get("tv")
        if not isinstance(tv_states, dict):
            return None
        value = tv_states.get("pictureMode")
        if not isinstance(value, str) or not value or value == "Ambient":
            return None
        return value

    def _get_ip_control_channel(self) -> str | None:
        """Return the latest tuner channel from the shared IP Control snapshot."""
        if self._get_ip_control_client() is None:
            return None

        coordinator = self._get_ip_control_state_coordinator()
        data = getattr(coordinator, "data", None)
        if not isinstance(data, dict) or data.get("powered_off"):
            return None

        # The snapshot is refreshed at the configured IP Control poll cadence, so
        # after switching the TV away from its tuner the previous poll's channel
        # is still in `data` until the next one. Cross-check the input recorded
        # in the same snapshot, or media_channel would keep reporting a channel
        # number — and media_content_type would keep saying CHANNEL — for up to
        # one poll cycle while the TV is already on HDMI.
        tv_states = data.get("tv")
        if isinstance(tv_states, dict):
            input_source = tv_states.get("inputSource")
            if (
                isinstance(input_source, str)
                and input_source.casefold() not in TUNER_INPUT_SOURCES
            ):
                return None

        channel_states = data.get("channel")
        if not isinstance(channel_states, dict):
            return None

        value = channel_states.get("channelNum")
        if isinstance(value, (str, int)):
            channel = str(value).strip()
            if channel:
                return channel

        return None

    async def _refresh_quick_settings_sources(self) -> None:
        """Re-read the TV's input list when the active input is read from it.

        The quick-settings channel has no change broadcast for inputs, so an
        input switched with the remote only shows by asking again. Asking on
        every media-player poll sent get.extsources every 5 s while the TV was
        on, Art Mode included. It is paced by the IP Control poll interval
        instead: the same piece of state, read locally by another path, so the
        two follow a change at the same speed and one setting governs both.

        Skipped while it cannot matter: an app in front, or IP Control already
        reporting an input that maps to the source list. _get_source takes
        those first and never reaches the quick-settings reading. Not skipped
        when the list also says which inputs are offered: IP Control names the
        input in use, not the ones that exist, so a device plugged in or
        unplugged would only show at the next reload.
        """
        client = self._quick_settings()
        if client is None or not client.sources:
            return
        if not self._offers_local_inputs():
            if self._running_app != DEFAULT_APP:
                return
            if (ip_input := self._get_ip_control_input_source()) and (
                self._resolve_source_by_id(ip_input)
                or (self._source_list and ip_input in self._source_list)
            ):
                return
        interval = self._get_option(
            CONF_IP_CONTROL_POLL_INTERVAL, DEFAULT_IP_CONTROL_POLL_INTERVAL
        )
        now = time.monotonic()
        if now - getattr(self, "_qs_sources_refreshed_at", 0.0) < interval:
            return
        self._qs_sources_refreshed_at = now
        await client.async_refresh_sources()

    def _quick_settings_input(self) -> str | None:
        """Map the active external input to its configured display name."""
        client = self._quick_settings()
        if client is None:
            return None
        for item in client.sources:
            if item.current:
                keys = (
                    f"KEY_{item.short_id}",
                    f"ST_{item.short_id}",
                    f"IP_{item.short_id}",
                )
                for name, key in (self._source_list or {}).items():
                    if key in keys:
                        return name
                return item.title
        return None

    def _get_source(self):
        """Return the current input source, holding a just-selected one."""
        derived = self._derive_source()
        pending = getattr(self, "_pending_source", None)
        if pending is None:
            return derived
        wanted, since = pending
        if (
            derived is None
            or derived == wanted
            or self._running_app != DEFAULT_APP
            or time.monotonic() - since > SOURCE_PENDING_GRACE
        ):
            self._pending_source = None
            return derived
        self._source = wanted
        return wanted

    def _derive_source(self):
        """Return the input source the TV reports."""
        if self.state != MediaPlayerState.ON:
            self._source = None
            return self._source

        self._sync_local_input_sources()

        # A running app is more specific than the physical TV input.
        if self._running_app != DEFAULT_APP:
            self._source = self._running_app
            return self._source

        # When IP Control is paired, prefer its local getTVStates.inputSource
        # over SmartThings. Resolve HDMI1/HDMI2/... back to the configured
        # display name (e.g. "PC" / "Chromecast") so media_player.source stays
        # consistent with source_list and mini-media-player selectors.
        if local_source := self._get_ip_control_input_source():
            if resolved := self._resolve_source_by_id(local_source):
                self._source = resolved[0]
                return self._source
            if self._source_list and local_source in self._source_list:
                self._source = local_source
                return self._source

        use_st: bool = self._st is not None and self._st.state == STStatus.STATE_ON
        if not use_st:
            self._source = self._quick_settings_input() or self._running_app
            return self._source

        if self._st.source in ["digitalTv", "TV", "dtv"]:
            cloud_key = "ST_TV"
        elif self._st.source:
            cloud_key = "ST_" + self._st.source
        else:
            cloud_key = None

        found_source = self._running_app
        for attr, value in self._source_list.items():
            if value == cloud_key:
                found_source = attr
                break
        else:
            if local_input := self._quick_settings_input():
                self._source = local_input
                return self._source
            # SmartThings knows which input the TV is on, but no entry in the
            # source list maps to it, so the reported source silently stays at
            # the generic running-app value and looks like "it never updates"
            # (#230). Happens when the source list is the default (KEY_* values,
            # no ST_* keys) or when discovery returned only some of the inputs.
            if cloud_key and cloud_key != self._last_unmapped_source:
                self._log.debug(
                    "SmartThings reports input %s, but no source list entry "
                    "maps to it (list: %s) — reported source stays %s",
                    cloud_key,
                    self._source_list,
                    found_source,
                )
            self._last_unmapped_source = cloud_key

        self._source = found_source
        return self._source

    @staticmethod
    def _ws_key_for_st_key(source_key: str) -> str | None:
        """The WebSocket key that does the same as this ST_ key, if any."""
        if direct := ST_KEY_WS_EQUIVALENT.get(source_key):
            return direct
        suffix = source_key.removeprefix("ST_HDMI")
        if suffix != source_key and suffix.isdigit():
            return f"KEY_HDMI{suffix}"
        return None

    @staticmethod
    def _input_for_ws_key(ws_key: str) -> str | None:
        """The getTVStates.inputSource value this key should produce, if any."""
        if ws_key == "KEY_TV":
            return "TV"
        suffix = ws_key.removeprefix("KEY_HDMI")
        if suffix != ws_key and suffix.isdigit():
            return f"HDMI{suffix}"
        return None

    async def _async_st_key_over_ws(self, source_key: str, reason: str) -> bool:
        """Send a ST_ key's WebSocket equivalent when SmartThings cannot be used.

        The art exit source option (and every other source switch) resolves to
        whatever key the source list holds, and a list auto-discovered from
        SmartThings holds only ST_ keys. The cloud being unreachable therefore
        took the whole feature down with it, which is the wrong order of
        preference now that SmartThings API access is a paid plan: the key goes
        over the LAN, costs nothing, and on a Frame is the ONLY local way to
        pick an input (IP Control's inputSourceControl is not implemented
        there — see IP_Control_Protocol_Reference.md).

        Nothing is promised about the key landing. A WebSocket key is
        fire-and-forget, so an input key is read back through IP Control when
        that is available; a model that ignores KEY_HDMI<n> then says so in the
        log instead of failing silently.
        """
        ws_key = self._ws_key_for_st_key(source_key)
        if ws_key is None:
            self._log.warning(
                "SmartThings %s. Command not sent: %s (no WebSocket key does "
                "the same thing)",
                reason,
                source_key,
            )
            return False

        self._log.info(
            "SmartThings %s; sending %s over the WebSocket instead of %s",
            reason,
            ws_key,
            source_key,
        )
        if not await self.async_send_command(ws_key):
            self._log.warning("Could not send %s over the WebSocket", ws_key)
            return False

        expected = self._input_for_ws_key(ws_key)
        client = self._get_ip_control_client()
        if expected is None or client is None:
            # Nothing to read back against: report the send, not the outcome.
            return True

        await asyncio.sleep(ST_FALLBACK_VERIFY_DELAY)
        try:
            states = await client.async_get_tv_states()
        except SamsungIPControlError as ex:
            self._log.debug("Could not read the input back after %s: %s", ws_key, ex)
            return True

        actual = states.get("inputSource")
        if actual == expected:
            self._log.debug("%s applied: the TV reports input %s", ws_key, actual)
            return True
        self._log.warning(
            "%s was sent but the TV still reports input %s, not %s — this "
            "model appears to ignore the numbered HDMI keys, so this source "
            "needs SmartThings or an IP_ entry in the source list",
            ws_key,
            actual,
            expected,
        )
        return False

    async def _smartthings_keys(self, source_key: str):
        """Manage the SmartThings key commands."""
        if source_key == "ST_TV" or source_key.startswith("ST_HDMI"):
            if await self._async_ip_source_fallback(source_key):
                return True
            if self._st and self._st.state == STStatus.STATE_ON:
                try:
                    await self._st.async_select_source(
                        "digitalTv" if source_key == "ST_TV" else source_key[3:]
                    )
                    return True
                except (
                    ClientConnectionError,
                    ClientResponseError,
                    asyncio.TimeoutError,
                ):
                    self._log.debug("SmartThings input fallback failed")
            return await self._async_st_key_over_ws(
                source_key, "input command unavailable"
            )

        if not self._st:
            return await self._async_st_key_over_ws(source_key, "is not configured")
        if self._st.state != STStatus.STATE_ON:
            return await self._async_st_key_over_ws(source_key, "is not available")

        if source_key.startswith("ST_VD:"):
            if cmd := source_key.replace("ST_VD:", ""):
                await self._st.async_select_vd_source(cmd)
        elif source_key == "ST_CHUP":
            await self._st.async_send_command("stepchannel", "up")
        elif source_key == "ST_CHDOWN":
            await self._st.async_send_command("stepchannel", "down")
        elif source_key.startswith("ST_CH"):
            ch_num = source_key.replace("ST_CH", "")
            if ch_num.isdigit():
                await self._st.async_send_command("selectchannel", ch_num)
        elif source_key in ["ST_MUTE", "ST_UNMUTE"]:
            await self._st.async_send_command(
                "audiomute", "off" if source_key == "ST_UNMUTE" else "on"
            )
        elif source_key == "ST_VOLUP":
            await self._st.async_send_command("stepvolume", "up")
        elif source_key == "ST_VOLDOWN":
            await self._st.async_send_command("stepvolume", "down")
        elif source_key.startswith("ST_VOL"):
            vol_lev = source_key.replace("ST_VOL", "")
            if vol_lev.isdigit():
                await self._st.async_send_command("setvolume", vol_lev)
        else:
            raise ValueError(f"Unsupported SmartThings command: {source_key}")

        return True

    async def _async_ip_source_fallback(self, source_key: str) -> bool:
        ws_key = self._ws_key_for_st_key(source_key)
        expected = self._input_for_ws_key(ws_key) if ws_key else None
        client = self._get_ip_control_client() if expected is not None else None
        if client is not None:
            entries = getattr(getattr(self, "hass", None), "config_entries", None)
            entry = entries.async_get_entry(self._entry_id) if entries else None
            context = (
                id(client),
                entry.data.get(CONF_IP_CONTROL_FW_VERSION) if entry else None,
            )
            if context != self._ip_input_source_context:
                self._ip_input_source_context = context
                self._ip_input_source_supported = None
            if self._ip_input_source_supported is False:
                return False
            if await self._async_ip_control_source("IP_" + expected, verify=True):
                return True
        return False

    def _log_st_error(self, st_error: bool):
        """Log start or end problem in ST communication"""
        if self._st_error_count == 0 and not st_error:
            return

        if st_error:
            if self._st_error_count == MAX_ST_ERROR_COUNT:
                return

            self._st_error_count += 1
            if self._st_error_count == MAX_ST_ERROR_COUNT:
                msg_chk = "Check connection status with TV on the phone App"
                if self._st_last_exc is not None:
                    self._log.error(
                        "%s - Error refreshing from SmartThings. %s. Error: %s",
                        self.entity_id,
                        msg_chk,
                        self._st_last_exc,
                    )
                else:
                    self._log.warning(
                        "%s - SmartThings report TV is off but status detected is on. %s",
                        self.entity_id,
                        msg_chk,
                    )
            return

        if self._st_error_count >= MAX_ST_ERROR_COUNT:
            self._log.warning("%s - Connection to SmartThings restored", self.entity_id)
        self._st_error_count = 0

    async def _async_load_device_info(
        self, force: bool = False, timeout: float | None = None
    ) -> dict[str, Any] | None:
        """Try to gather infos of this TV.

        ``timeout`` overrides the REST client's own (longer) timeout for this
        one call — see POWER_PROBE_OFF_TIMEOUT. A timeout is indistinguishable
        from any other failure here: both mean "no answer", and both return
        None.
        """
        if self._device_info is not None and not force:
            return self._device_info

        try:
            request = self._rest_api.async_rest_device_info()
            if timeout is not None:
                request = asyncio.wait_for(request, timeout=timeout)
            device_info: dict[str, Any] = await request
            # This payload is ~40 mostly-immutable fields (model, MAC, codec
            # support...) refetched every poll cycle, so dumping it whole each
            # time buried real events under tens of MB of noise — 21% of a 26h
            # debug log. Log it in full only when it actually changes, and a
            # one-liner with the field that does (PowerState) otherwise.
            if device_info != self._device_info:
                self._log.debug("Device info on %s is: %s", self._host, device_info)
            else:
                self._log.debug(
                    "Device info on %s unchanged (PowerState=%s)",
                    self._host,
                    (device_info.get("device") or {}).get("PowerState"),
                )
            self._device_info = device_info
            # When this reading was taken. PowerState is a snapshot like the IP
            # Control ones, so _art_mode_is_on() can weigh an art_mode_changed
            # broadcast against it (_art_broadcast_overrides) instead of
            # trusting a 'standby' that predates the broadcast (#326).
            self._device_info_at = time.monotonic()
        except Exception as ex:  # pylint: disable=broad-except
            # %r: a timeout's str() is empty, which left "...on <host>: ".
            self._log.debug("Error retrieving device info on %s: %r", self._host, ex)
            return None

        return self._device_info

    def _should_poll_st(self) -> bool:
        """Decide whether to hit the SmartThings cloud on this cycle.

        The local WebSocket is the primary state source, so SmartThings is
        polled only for cloud-only data (channel name, picture/sound mode) at a
        throttled cadence: the configurable interval while the TV is ON, and
        the configurable keepalive (``st_poll_off_interval``, default 300 s)
        otherwise — or no poll at all while off when that option is 0, which
        leaves power-on to local detection (#487). With the on-interval at 0
        there is no periodic poll while on either: only the wake edge below
        polls, once per power-on (#490). Power-on is
        detected locally: on the *transition* of the local WebSocket to
        connected, force one immediate poll so cloud-only fields refresh right
        away instead of lagging by the throttle interval. We key off the
        transition (not the level) because a Frame showing Art keeps the WS
        connected while HA still reports state OFF — a level check would then
        force a poll every cycle and defeat the throttle.

        ``self._state`` still holds the *previous* cycle's power here, because
        this runs before ``_check_status`` in ``_async_update`` — which is
        exactly what we want to gate on.
        """
        now = time.monotonic()
        ws_connected = self._ws.is_connected
        wake_edge = ws_connected and not self._ws_was_connected
        self._ws_was_connected = ws_connected
        if self._st_poll_on_interval == ST_POLL_ON_DISABLED and (
            not ws_connected or self._art_mode_is_on() is True
        ):
            # Off or showing art: the next time the TV is on, read once. A
            # Frame keeps its WebSocket up in Art Mode, so leaving art gives no
            # wake edge — this is what makes it count as a power-on (#490).
            self._st_on_read_pending = True
        if st_backoff_active(self.hass, self._entry_id):
            # Quota used up, client blocked or rate limited: the next call
            # would get the same answer and count against the quota again.
            return False
        if wake_edge:
            self._st_last_poll = now
            self._st_on_read_pending = False
            return True
        if self._st_auth_error_count >= MAX_ST_AUTH_ERROR_COUNT:
            # SmartThings is refusing this device id outright. Keep a slow
            # heartbeat so a reconfigure is picked up without a restart, but
            # stop polling at the normal cadence.
            interval = ST_POLL_AUTH_ERROR_INTERVAL
        elif self._state == MediaPlayerState.ON:
            if self._st_poll_on_interval == ST_POLL_ON_DISABLED:
                # On, and SmartThings is asked only at power-on: once after the
                # TV came on (or left Art Mode) unless the wake edge above
                # already read it, and again only if that read failed — after
                # a back-off that grows with every failure (const.py).
                if not self._st_on_read_pending:
                    return False
                delay = st_poll_on_retry_delay(self._st_on_read_failures)
                if now - self._st_last_poll < delay:
                    return False
                self._st_last_poll = now
                self._st_on_read_pending = False
                return True
            interval = self._st_poll_on_interval
        elif self._st_poll_off_interval == ST_POLL_OFF_DISABLED:
            # Off (a Frame showing art included) and the user chose not to
            # poll the cloud then: the wake edge above still forces a poll.
            return False
        else:
            interval = self._st_poll_off_interval
        if now - self._st_last_poll >= interval:
            self._st_last_poll = now
            return True
        return False

    def _note_st_read_result(self, ok: bool) -> None:
        """At on-interval 0, owe the read again after a failure (#490).

        A success resets the back-off; each failure lengthens it
        (st_poll_on_retry_delay), so a cloud that keeps failing is not asked
        every 30 s for as long as the TV is on.
        """
        if ok:
            self._st_on_read_failures = 0
        elif self._st_poll_on_interval == ST_POLL_ON_DISABLED:
            self._st_on_read_pending = True
            self._st_on_read_failures += 1

    @staticmethod
    def _st_error_is_authorization(exc: Exception) -> bool:
        """True when SmartThings refused the device rather than merely failing.

        A 401 or 403, from pysmartthings or a raw HTTP call; see st_errors for
        how older pysmartthings releases without the exception classes are
        read. A false positive only slows polling down and shows a notice the
        user can dismiss; a false negative just keeps today's behaviour.
        """
        return classify_st_error(exc) is StErrorKind.REFUSED

    def _allow_st_refresh(self) -> bool:
        """Return whether the active SmartThings refresh command should run.

        Home Assistant reports a Frame displaying Art Mode as OFF even though
        the panel and its network services are still active, so the
        media_player state alone cannot be the gate: it would stop refreshing
        a Frame that is perfectly awake.

        A pending power-off wins outright — we asked for standby, so stop
        talking to the panel at once, before the cloud or any cache catches up.
        Otherwise normal viewing refreshes, and anything else defers to
        ``_art_mode_is_on()``, the integration's single source of truth for
        "is this panel actually doing something".

        That delegation is the whole point: ``_art_mode_is_on()`` already
        consults device_info ``PowerState='standby'``, but only *after* the IP
        Control reading, because a 2025 Frame reports ``standby`` while Art
        Mode is ON (see ``SamsungTVAsyncArt.in_artmode``). Testing PowerState
        here instead would invert that order and suppress the refresh on
        exactly the awake Frame this gate is meant to keep refreshing.

        Unknown (``None``) counts as "do not refresh": the throttle does not
        advance on a skipped call, so the next poll that knows better sends it
        immediately.
        """
        if self._power_off_in_progress():
            return False

        if self._state == MediaPlayerState.ON:
            return True

        return self._art_mode_is_on() is True

    async def _async_st_update(self, **kwargs) -> bool | None:
        """Update SmartThings state of device."""
        # With the on-interval at 0 the ~1/min refresh command is skipped as
        # well, otherwise it would cost most of what the option saves (#490).
        # Decided before the try: a fault here must not pass for a cloud error.
        allow_refresh = (
            self._st_poll_on_interval != ST_POLL_ON_DISABLED
            and self._allow_st_refresh()
        )
        try:
            async with asyncio.timeout(ST_UPDATE_TIMEOUT):
                await self._st.async_device_update(
                    self._use_channel_info,
                    allow_refresh=allow_refresh,
                )
        except (asyncio.TimeoutError, ClientConnectionError) as exc:
            self._log.debug("%s - SmartThings error: [%s]", self.entity_id, exc)
            self._st_last_exc = exc
            return False
        except Exception as exc:  # pylint: disable=broad-except
            # A SmartThings cloud failure (expired token, rate limit, API
            # change) must not propagate out of async_update: HA would mark
            # the whole entity unavailable, and dependent entities (art mode
            # switch, frame art sensor) would wrongly report the TV as off.
            # Local WebSocket control keeps working without SmartThings.
            kind = classify_st_error(exc)
            if kind in _ST_QUIET_KINDS or (
                isinstance(exc, ClientResponseError) and kind is StErrorKind.OTHER
            ):
                # Transient, a raw HTTP error with nothing to act on, or a quota
                # / blocked client that _note_st_account_error reports itself.
                self._log.debug(
                    "%s - SmartThings error (%s): [%s]", self.entity_id, kind, exc
                )
            elif type(exc) is not type(self._st_last_exc):
                self._log.warning(
                    "%s - SmartThings update failed, continuing with local"
                    " control only: %s",
                    # entity_id is still None during setup, which logged a
                    # bare "None - ..." line right when a first-run failure is
                    # most likely to be read.
                    self.entity_id or self._name,
                    exc,
                )
            self._st_last_exc = exc
            self._note_st_account_error(kind, exc)
            self._note_st_auth_error(exc)
            return False

        self._st_last_exc = None
        self._clear_st_account_error()
        # Let the power coordinator reuse this status read (same device).
        hass_data = getattr(self.hass, "data", None) or {}
        if isinstance(
            entry_data := hass_data.get(DOMAIN, {}).get(self._entry_id), dict
        ):
            entry_data[DATA_ST_STATUS] = self._st
        # When this cloud reading was taken. Like the IP Control snapshots and
        # device_info, the SmartThings state describes the TV as of the moment
        # the cloud answered, so _art_mode_is_on() can weigh an art_mode_changed
        # broadcast against it instead of trusting a reading the panel has
        # already moved past (#12).
        self._st_state_at = time.monotonic()
        if self._st_auth_error_count:
            self._log.info(
                "%s - SmartThings is answering again, resuming normal polling",
                self.entity_id or self._name,
            )
            self._st_auth_error_count = 0
        # Also tells the account-wide check this TV is accepted (no-op when it
        # already was), so one refused TV among working ones is not taken for
        # a missing API plan.
        report_smartthings_access(self.hass, self._entry_id, self._name, False)
        return True

    def _note_st_account_error(self, kind: StErrorKind, exc: Exception) -> None:
        """Hold the cloud off after a quota, blocked-client or rate-limit answer.

        Unlike a 403, these are not about this TV's device id and do not need
        three in a row to be sure: the next call gets the same answer and, for
        a used-up quota, only counts against it again. A quota or blocked
        client also raises its own notification, once.
        """
        if (seconds := backoff_for(kind)) is None:
            return
        set_st_backoff(self.hass, self._entry_id, seconds)
        method = {
            StErrorKind.QUOTA: METHOD_SMARTTHINGS_QUOTA,
            StErrorKind.BLOCKED: METHOD_SMARTTHINGS_BLOCKED,
        }.get(kind)
        if method is None or getattr(self, "_st_account_error", None) is kind:
            return
        self._st_account_error = kind
        self._log.warning(
            "%s - SmartThings refused the request (%s): %s. Holding SmartThings "
            "off for %ds; see the notification",
            self.entity_id or self._name,
            kind,
            exc,
            seconds,
        )
        notify_token_problem(self.hass, self._entry_id, method, self._name)

    def _clear_st_account_error(self) -> None:
        """SmartThings answered: lift the hold and its notification.

        A hold that simply ran out (a rate limit) needs no clearing: an
        expired one holds nothing off.
        """
        if getattr(self, "_st_account_error", None) is None:
            return
        clear_st_backoff(self.hass, self._entry_id)
        self._log.info(
            "%s - SmartThings is answering again after %s",
            self.entity_id or self._name,
            self._st_account_error,
        )
        self._st_account_error = None
        for method in (METHOD_SMARTTHINGS_QUOTA, METHOD_SMARTTHINGS_BLOCKED):
            clear_token_problem(self.hass, self._entry_id, method)

    def _note_st_auth_error(self, exc: Exception) -> None:
        """Count an authorization refusal and, past the threshold, act on it."""
        if not self._st_error_is_authorization(exc):
            self._st_auth_error_count = 0
            return
        if self._st_auth_error_count >= MAX_ST_AUTH_ERROR_COUNT:
            return
        self._st_auth_error_count += 1
        if self._st_auth_error_count < MAX_ST_AUTH_ERROR_COUNT:
            return
        self._log.error(
            "%s - SmartThings refused this device %d times in a row (%s). "
            "Either the account has no SmartThings API plan (from 15 December "
            "2026 Samsung deactivates the keys of owners without one; every TV "
            "on the account is then refused), or the stored device id is no "
            "longer valid (after a mainboard repair, or when the TV is re-added "
            "in the SmartThings app). Slowing polling to %ds; see the "
            "notification.",
            self.entity_id or self._name,
            self._st_auth_error_count,
            exc,
            ST_POLL_AUTH_ERROR_INTERVAL,
        )
        report_smartthings_access(self.hass, self._entry_id, self._name, True)

    async def async_update(self):
        """Update state of device."""
        start_time = time.monotonic()
        self._attach_quick_settings_readback()
        try:
            await self._async_update()
        finally:
            elapsed = time.monotonic() - start_time
            if elapsed > SCAN_INTERVAL.total_seconds():
                self._note_slow_update(elapsed)

    def _note_slow_update(self, elapsed: float) -> None:
        """Report an update that overran the scan interval, without flooding.

        An update of a TV that turned out to be OFF is slow *because* the TV is
        off — the probe has to time out before we can say so — and warning about
        the expected consequence of a known state is noise. That case goes to
        debug. A reachable TV that is genuinely slow still warns, but at most
        once per SLOW_UPDATE_WARN_INTERVAL, carrying the count it stands for
        (#248: 13 TVs produced 557 warnings in 84 minutes, 96% of them from the
        two that were asleep).
        """
        if self._state != MediaPlayerState.ON:
            self._log.debug(
                "%s - Update took %.1fs (TV is off; the power probe has to time "
                "out before that is known)",
                self.entity_id,
                elapsed,
            )
            return

        now = time.monotonic()
        if now - self._slow_update_last_warn < SLOW_UPDATE_WARN_INTERVAL:
            self._slow_update_suppressed += 1
            return

        if self._slow_update_suppressed:
            self._log.warning(
                "%s - Update took %.1fs, longer than the %.0fs scan interval "
                "(%d further slow updates since the last warning)",
                self.entity_id,
                elapsed,
                SCAN_INTERVAL.total_seconds(),
                self._slow_update_suppressed,
            )
        else:
            self._log.warning(
                "%s - Update took %.1fs, longer than the %.0fs scan interval",
                self.entity_id,
                elapsed,
                SCAN_INTERVAL.total_seconds(),
            )
        self._slow_update_last_warn = now
        self._slow_update_suppressed = 0

    async def _async_update(self):
        """Perform the actual state update."""
        self._attach_external_audio_listener()

        # Refresh OAuth token if needed (before any SmartThings API call)
        if self._auth_method == AUTH_METHOD_OAUTH:
            await self._async_refresh_oauth_token()
        elif self._auth_method == AUTH_METHOD_ST_ENTRY and self._st:
            await self._async_refresh_st_entry_token()

        # Required to get source and media title. SmartThings is the fallback
        # data source (cloud-only fields), throttled and gated on local power;
        # skip the cloud call entirely on cycles where the throttle says so.
        st_error: bool | None = None
        if self._st and self._should_poll_st():
            if (st_update := await self._async_st_update()) is not None:
                st_error = not st_update
                self._note_st_read_result(st_update)

        result = await self._check_status()
        if not self._started_up or not result:
            use_mute_check = False
            self._fake_on = None
        else:
            use_mute_check = self._use_mute_check

        if use_mute_check and self._state == MediaPlayerState.OFF:
            first_detect = self._fake_on is None
            if first_detect or self._fake_on is True:
                if (is_muted := await self._upnp.async_get_mute()) is None:
                    self._fake_on = True
                else:
                    self._fake_on = is_muted
                if self._fake_on:
                    if first_detect:
                        self._log.debug(
                            "%s - Detected fake power on, status not updated",
                            self.entity_id,
                        )
                    result = False

        if st_error is not None:
            if result and not st_error:
                st_error = self._st.state != STStatus.STATE_ON
            self._log_st_error(st_error)

        self._state = MediaPlayerState.ON if result else MediaPlayerState.OFF
        self._started_up = True

        # Deferred art thread disable: if media_player loaded before sensor,
        # DATA_ART_API wasn't available in __init__. Check on each update.
        if not self._ws._art_thread_disabled:
            entry_data = self.hass.data.get(DOMAIN, {}).get(self._entry_id, {})
            if entry_data.get(DATA_ART_API):
                self._ws.disable_art_thread()
                self._log.debug(
                    "Deferred: disabled SamsungArt thread (art.py now active)"
                )

        # Reload SmartThings sources once after first successful ST update
        # _st_sources_loaded prevents repeated calls once sources are loaded
        if self._st and not self._st_sources_loaded and self._st.source_list:
            self._get_st_sources()
            if not self._default_source_used:
                self._st_sources_loaded = True

        # Use physical state so artwork still gets app and volume updates.
        if self._state == MediaPlayerState.ON and not self._power_off_in_progress():
            if self._delayed_set_source:
                difference = (
                    dt_util.utcnow() - self._delayed_set_source_time
                ).total_seconds()
                if difference > DELAYED_SOURCE_TIMEOUT:
                    self._delayed_set_source = None
                else:
                    await self._async_select_source_delayed(self._delayed_set_source)
            await self._refresh_quick_settings_sources()
            await self._async_load_device_info()
            await self._async_update_rest_app_status()
            await self._update_volume_info()
            self._get_running_app()
            await self._update_media()

        if self._state == MediaPlayerState.OFF:
            self._rest_app_name = self._rest_app_id = None
            self._rest_app_observed_at = None
            self._rest_app_last_poll = None
            self._end_of_power_off = None

    def send_command(
        self,
        payload,
        command_type=CMD_SEND_KEY,
        key_press_delay: float = 0,
        press=False,
    ):
        """Send a key to the tv and handles exceptions."""
        if key_press_delay < 0:
            key_press_delay = None  # means "default" provided with constructor

        ret_val = False
        try:
            if command_type == CMD_RUN_APP:
                ret_val = self._ws.run_app(payload)
            elif command_type == CMD_RUN_APP_REMOTE:
                app_cmd = payload.split(",")
                app_id = app_cmd[0]
                action_type = ""
                meta_tag = ""
                if len(app_cmd) > 1:
                    action_type = app_cmd[1].strip()
                if len(app_cmd) > 2:
                    meta_tag = app_cmd[2].strip()
                ret_val = self._ws.run_app(
                    app_id, action_type, meta_tag, use_remote=True
                )
            elif command_type == CMD_RUN_APP_REST:
                result = self._ws.rest_app_run(payload)
                self._log.debug("Rest API result launching app %s: %s", payload, result)
                ret_val = True
            elif command_type == CMD_OPEN_BROWSER:
                ret_val = self._ws.open_browser(payload)
            elif command_type == CMD_SEND_TEXT:
                ret_val = self._ws.send_text(payload)
            elif command_type == CMD_SEND_KEY:
                hold_delay = 0
                source_keys = payload.split(",")
                key_code = source_keys[0]
                if len(source_keys) > 1:

                    def get_hold_time():
                        hold_time = source_keys[1].replace(" ", "")
                        if not hold_time:
                            return 0
                        if not hold_time.isdigit():
                            return 0
                        hold_time = int(hold_time) / 1000
                        return min(hold_time, KEYHOLD_MAX_DELAY)

                    hold_delay = get_hold_time()

                if hold_delay > 0:
                    ret_val = self._ws.hold_key(key_code, hold_delay)
                else:
                    ret_val = self._ws.send_key(
                        key_code, key_press_delay, "Press" if press else "Click"
                    )
            else:
                self._log.debug(
                    "Send command: invalid command type -> %s", command_type
                )

        except (ConnectionResetError, AttributeError, BrokenPipeError):
            self._log.debug(
                "Error in send_command() -> ConnectionResetError/AttributeError/BrokenPipeError"
            )

        except WebSocketTimeoutException:
            self._log.debug(
                "Failed sending payload %s command_type %s",
                payload,
                command_type,
                exc_info=True,
            )

        except OSError as ex:
            self._log.debug("Error in send_command() -> OSError: %r", ex)

        return ret_val

    async def async_send_command(
        self,
        payload,
        command_type=CMD_SEND_KEY,
        key_press_delay: float = 0,
        press=False,
    ):
        """Send a key to the tv in async mode."""
        return await self.hass.async_add_executor_job(
            self.send_command, payload, command_type, key_press_delay, press
        )

    async def async_send_text(self, text: str) -> None:
        """Type a text string on the TV (e.g. into a focused search box).

        Uses the Samsung WebSocket ``SendInputString`` mechanism. The TV only
        accepts it when a text field is currently open and focused on screen
        (a search box, a login form, ...), otherwise the keystrokes go nowhere.
        This is the same path used by ``media_player.play_media`` with
        ``media_content_type: send_text``, exposed as a first-class service so
        it is discoverable and usable by remote-keyboard cards.
        """
        await self.async_send_command(text, CMD_SEND_TEXT)

    async def _update_media(self):
        """Update media and logo status."""
        logo_option_changed = False
        new_media_title = self._get_new_media_title()

        if not new_media_title:
            self._attr_media_title = None
            self._attr_media_image_url = None
            self._attr_media_image_remotely_accessible = False
            return

        new_logo_option = LogoOption(
            self._get_option(CONF_LOGO_OPTION, self._logo_option.value)
        )
        if self._logo_option != new_logo_option:
            self._logo_option = new_logo_option
            self._logo.set_logo_color(new_logo_option)
            logo_option_changed = True

        if not logo_option_changed:
            logo_option_changed = self._logo.check_requested()

        if not logo_option_changed:
            # In Art Mode the title stays "Art Mode" while the underlying
            # artwork (current.jpg) changes, so don't skip the refresh just
            # because the title is unchanged.
            if (
                new_media_title != ART_MODE_MEDIA_TITLE
                and self._attr_media_title
                and new_media_title == self._attr_media_title
                and self._media_icon_app(new_media_title) == self._last_icon_app
            ):
                return

        remote_access = False
        if new_media_title == ART_MODE_MEDIA_TITLE:
            # Use the currently displayed artwork as the media image, maintained
            # by the Frame Art coordinator to its private current.jpg (art_files).
            media_image_url = self._art_mode_media_image()
        elif (
            media_image_url := await self._local_media_image(new_media_title)
        ) is None and (
            media_image_url := await self._tv_app_icon_url(new_media_title)
        ) is None:
            media_image_url = await self._logo.async_find_match(new_media_title)
            remote_access = media_image_url is not None

        # In Art Mode this runs every update to catch a new artwork; log only
        # what changed, not one identical line every few seconds.
        if (
            new_media_title != self._attr_media_title
            or media_image_url != self._attr_media_image_url
        ):
            self._log.debug(
                "New media title is: %s, old media title is: %s, running app is: %s",
                new_media_title,
                self._attr_media_title or "<none>",
                self._running_app,
            )

        self._attr_media_title = new_media_title
        self._attr_media_image_url = media_image_url
        self._attr_media_image_remotely_accessible = remote_access
        self._last_icon_app = self._media_icon_app(new_media_title)

    def _mapped_channel_name(self) -> str | None:
        """Return the configured name for the current tuner channel."""
        if not self._is_on_tuner():
            return None
        channel = self.media_channel
        if channel is None:
            return None
        channel_logo_map = self._get_option(CONF_CHANNEL_LOGO_MAP, {})
        if not isinstance(channel_logo_map, dict):
            return None
        name = channel_logo_map.get(str(channel).strip())
        return name.strip() if isinstance(name, str) and name.strip() else None

    def _art_mode_media_image(self) -> str | None:
        """Return the local URL of the current artwork, if available.

        The Frame Art coordinator downloads the currently displayed artwork to
        the TV's private Frame Art folder (art_files, #472) and serves it
        through the integration's art view. We reuse it as the media image
        while in Art Mode so the media_player card shows the artwork instead
        of a generic logo. The URL carries the file's mtime, so it changes
        with the artwork and the browser does not keep a stale copy.
        """
        return art_file_url(
            self.hass, self._entry_id, art_dir(self.hass, self._entry_id, "current.jpg")
        )

    def _get_new_media_title(self):
        """Get the current media title."""
        if self._state != MediaPlayerState.ON:
            return None

        # A Frame entering Art Mode keeps reporting its previous source over
        # SmartThings (cloud) for ~30-45s before it switches the running app
        # to "art", so relying on the ST signal alone leaves the card showing
        # the stale source (e.g. an HDMI input) the whole time. The local
        # art-mode signal (IP Control / async Art API / WS) flips within ~1s,
        # so trust it for the title too.
        art_on = self._art_mode_is_on()
        if art_on:
            return ART_MODE_MEDIA_TITLE

        if self._rest_app_id is not None:
            return self._rest_app_name

        if self._running_app == DEFAULT_APP:
            if self._st and self._st.state != STStatus.STATE_OFF:
                if self._st.source in ["digitalTv", "TV"]:
                    channel_name = (self._st.channel_name or "").strip()
                    channel_number = str(self._st.channel or "").strip()
                    if (
                        channel_name
                        and channel_name.casefold()
                        not in {
                            "tv",
                            "digitaltv",
                        }
                        and channel_name != channel_number
                    ):
                        if self._show_channel_number and channel_number:
                            return f"{channel_name} ({channel_number})"
                        return channel_name
                    if mapped_channel_name := self._mapped_channel_name():
                        channel_number = str(
                            self.media_channel or channel_number
                        ).strip()
                        if self._show_channel_number and channel_number:
                            return f"{mapped_channel_name} ({channel_number})"
                        return mapped_channel_name
                    if channel_number:
                        return channel_number
                    return None

                if (run_app := self._st.channel_name) and run_app != "":
                    # On a Frame TV, SmartThings reports the "running app" as
                    # "art" while Art Mode is displayed. That is not a real app
                    # — surface it as Art Mode (the artwork image is set as the
                    # media image in _update_media). But only when nothing local
                    # knows better: the cloud keeps reporting "art" ~30-45 s
                    # after the panel has left it, and a definite local False
                    # has already weighed SmartThings where it is allowed to win
                    # (_art_mode_is_on). Measured: art off at 22:13:48, title
                    # still "Art Mode" until 22:14:20 while art_mode_status read
                    # off. Fall through to the real input instead.
                    if run_app.lower() == "art":
                        if art_on is None:
                            return ART_MODE_MEDIA_TITLE
                    else:
                        # the channel name holds the running app ID
                        # regardless of the self._cloud_source value
                        # if the app ID is in the configured apps but is not
                        # running_app, means that this is not the real running
                        # app / media title
                        st_apps = self._app_list_st or {}
                        if run_app not in list(st_apps.values()):
                            # Resolve app ID to human-readable name
                            app_name = self._resolve_app_name(run_app)
                            return app_name or run_app

            source = self._get_source()
            tuner_source = (
                self._tuner_source_name()
                if getattr(self, "_source_list", None)
                else None
            )
            if (
                isinstance(source, str)
                and (source.casefold() in TUNER_INPUT_SOURCES or source == tuner_source)
                and self._is_on_tuner()
                and (mapped_channel_name := self._mapped_channel_name())
            ):
                channel_number = str(self.media_channel or "").strip()
                if self._show_channel_number and channel_number:
                    return f"{mapped_channel_name} ({channel_number})"
                return mapped_channel_name

        media_title = self._get_source()
        if media_title and media_title != DEFAULT_APP:
            return media_title
        return None

    def _media_icon_app(self, media_title: str | None) -> str | None:
        """The app whose icon goes with ``media_title``.

        The app named by the title first: the running-app scan lags a
        switch by up to ~9 s, and taking its app gave each app the previous
        one's icon (Swisscom blue TV showed SmartThings', then YouTube
        showed Swisscom's). The running app only when no app has that name.
        """
        if self._rest_app_id is not None:
            return None
        apps = self._app_list or {}
        if media_title:
            wanted = media_title.casefold()
            for name in apps:
                if name.casefold() == wanted:
                    return name
        if self._running_app in (None, DEFAULT_APP):
            return None
        return self._running_app

    async def _tv_app_icon_url(self, media_title: str | None = None) -> str | None:
        """A media image URL for the current app's own icon, fetched from the TV.

        The home-screen tiles name each app's icon file and get.icon returns
        it (a 152x152 PNG) over the quick-settings channel. It replaces the
        online logo match, which picked "awesometv" for Swisscom blue TV.
        Each icon is fetched once and kept in memory; the URL is a marker
        served by async_get_media_image, so nothing is written to disk.
        """
        app_id = self._rest_app_id
        if app_id is None:
            app_name = self._media_icon_app(media_title)
            if app_name is None or not self._app_list:
                return None
            app_id = self._app_list.get(app_name)
        client = self._quick_settings_client()
        tile = client.find_app(app_id) if client and app_id else None
        if tile is None or not tile.icon_path:
            return None
        if app_id not in self._tv_app_icons:
            if not client.connected:
                return None
            data = await client.async_get_icon(tile.icon_path)
            if not data:
                return None
            self._tv_app_icons[app_id] = data
        return f"{TV_APP_ICON_URL}{app_id}"

    async def async_get_media_image(self) -> tuple[bytes | None, str | None]:
        """Serve an app icon fetched from the TV; anything else as usual."""
        url = self.media_image_url
        if url and url.startswith(TV_APP_ICON_URL):
            data = self._tv_app_icons.get(url[len(TV_APP_ICON_URL) :])
            return (data, "image/png") if data else (None, None)
        return await super().async_get_media_image()

    async def _local_media_image(self, media_title):
        """Get local media image if available."""
        if not self._get_option(CONF_USE_LOCAL_LOGO, True):
            return None
        app_id = self._rest_app_id or media_title
        if self._rest_app_id is None and self._running_app != DEFAULT_APP:
            if run_app_id := self._app_list.get(self._running_app):
                app_id = run_app_id

        _, _, logo_file = _get_default_app_info(app_id)
        return await self.hass.async_add_executor_job(
            self._local_image_url.get_image_url, media_title, logo_file
        )

    def _speaker_output_is_internal(self) -> bool | None:
        """Return whether the TV's speaker output is its internal speakers.

        Prefer fresh shared IP status, then the Speaker Select entity published
        by this entry (IP Control or SmartThings). None means the output is
        unknown; callers must not treat that as evidence of external speakers.
        """
        if (shared := self._shared_speaker_is_internal()) is not None:
            return shared
        output = self._speaker_output_state()
        if output is None:
            return None
        return "internal" in output.lower()

    def _speaker_output_entity_ids(self) -> tuple[str, ...]:
        entry_id = getattr(self, "_entry_id", None)
        if entry_id is None:
            return ()
        registry = er.async_get(self.hass)
        return tuple(
            entity.entity_id
            for entity in registry.entities.get_entries_for_config_entry_id(entry_id)
            if entity.domain == "select"
            and (
                entity.unique_id.endswith("_ip_control_speaker_select")
                or entity.unique_id.endswith("_st_media_output")
            )
        )

    def _speaker_output_state(self) -> str | None:
        """The Speaker Select entity's published state, or None when unknown."""
        for entity_id in self._speaker_output_entity_ids():
            state = self.hass.states.get(entity_id)
            if state is None or state.state in ("unavailable", "unknown"):
                return None
            return state.state
        return None

    def _ip_volume_refused_on_current_output(self) -> bool:
        """Whether directVolumeControl was refused on the output selected now."""
        return (
            self._ip_volume_refused_output is not None
            and self._speaker_output_state() == self._ip_volume_refused_output
        )

    @property
    def supported_features(self) -> int:
        """Flag media player features that are supported."""
        features = SUPPORT_SAMSUNGTV_SMART

        if self.state == MediaPlayerState.ON:
            features |= MediaPlayerEntityFeature.BROWSE_MEDIA

        if self._st or self._local_sound_mode_layer() is not None:
            features |= MediaPlayerEntityFeature.SELECT_SOUND_MODE

        # Preserve the 8.7.0 protection for external receivers/soundbars unless
        # this specific TV has positively demonstrated directVolumeControl — on
        # the output selected now: support shown on the internal speakers says
        # nothing about an AVR the TV cannot read the volume of.
        if self._speaker_output_is_internal() is False and (
            self._ip_absolute_volume_supported is not True
            or self._ip_volume_refused_on_current_output()
        ):
            features &= ~MediaPlayerEntityFeature.VOLUME_SET

        return features

    def _smartthings_reports_art(self) -> bool:
        """Return True if the SmartThings cloud reports the running app as art."""
        if not self._st or self._st.state == STStatus.STATE_OFF:
            return False
        return (self._st.channel_name or "").lower() == "art"

    def _latest_art_broadcast(self) -> tuple[bool, float] | None:
        """The latest art_mode_changed broadcast as (state, arrival time)."""
        art_api = (
            self.hass.data.get(DOMAIN, {}).get(self._entry_id, {}).get(DATA_ART_API)
        )
        return getattr(art_api, "art_mode_last_broadcast", None)

    def _device_info_unreachable(self) -> bool:
        """Whether this TV has gone silent on device info long enough to be off.

        ``_check_status`` force-reads device info on every poll for any TV that
        reports PowerState, with a short timeout while the set is believed off
        (POWER_PROBE_OFF_TIMEOUT). ``_async_load_device_info`` stamps
        ``_device_info_at`` only when that read is answered, so the age of that
        stamp is how long the REST endpoint has been unreachable.

        Gated three ways, because a stale stamp on its own proves nothing:
        while we believe the TV is on the probe is answering by definition; a
        TV that has never answered has no baseline to measure from; and a TV
        whose device info carries no PowerState is not probed on this path at
        all, so its stamp ages for an unrelated reason.
        """
        if self._state == MediaPlayerState.ON:
            return False
        if self._device_info_at is None:
            return False
        if self._get_device_spec("PowerState") is None:
            return False
        return time.monotonic() - self._device_info_at > ART_UNREACHABLE_WINDOW

    def _art_broadcast_overrides(self, observed_at: float | None) -> bool | None:
        """The broadcast art state, when it outranks a reading taken at observed_at.

        An art_mode_changed broadcast is the TV announcing the transition; the
        IP Control readings (artModeControl, getTVStates.pictureMode) only
        describe the panel as of when they were asked for, and can trail it:

        - a reading older than the broadcast is simply out of date. Measured on
          an LS03D: art on at 22:04:14.4, broadcast received, yet at 22:04:19.4
          the snapshot taken before the switch still read a real picture mode —
          art_mode_status said off, the Art Mode sliders went unavailable and
          _ensure_art_mode_ready logged "the reading is stale" on a write that
          had just succeeded;
        - a reading taken soon after can still be behind: a 2023 32" Frame
          broadcast Art Mode ON while getTVStates had not reached "Ambient" 11 s
          later (ART_MODE_PANEL_CONFLICT_WINDOW in switch.py, same 20 s).

        So the broadcast wins over any reading taken before
        ART_BROADCAST_GRACE has elapsed since it. A reading taken after that
        is the authority again: a channel that froze long ago (#248) or a
        broadcast the panel never followed loses to it. Returns None — the
        reading stands — when there is no broadcast or the reading carries no
        time (a powerOff, which nothing overrides). Only broadcasts count: a
        get_artmode_status reply can be the stale latch of #273.

        The window is bounded in wall-clock terms as well, because comparing
        the two timestamps alone assumes the reading keeps being refreshed.
        When it stops, "newer than the last reading" stays true forever:
        _async_load_device_info only stamps _device_info_at on success, so a TV
        that drops off the network freezes it and every later broadcast
        outranks it for good. Measured on the #326 Frame: real standby at
        22:50:14 announced itself as go_to_standby + art_mode_changed='on'
        (the TV sends that same pair when *entering* Art Mode), REST then timed
        out on every poll, and the last reading — PowerState='standby' from
        22:44:54 — stayed frozen behind the broadcast. Art Mode read 'on' with
        the panel dark until REST answered again at 22:54:02, nearly four
        minutes later. Past the grace period a broadcast is no longer the
        newer word on a reading that simply is not coming, so it stops
        overriding and the frozen reading is allowed to stand.
        """
        if observed_at is None:
            return None
        broadcast = self._latest_art_broadcast()
        if broadcast is None:
            return None
        art_on, heard_at = broadcast
        if observed_at >= heard_at + ART_BROADCAST_GRACE:
            return None
        if time.monotonic() >= heard_at + ART_BROADCAST_GRACE:
            return None
        return art_on

    def _art_mode_is_on(self) -> bool | None:
        """Return the authoritative local Art Mode state, or None if unknown.

        Single source of truth for both the ``art_mode_status`` attribute and
        the media title. Priority order (see extra_state_attributes for the
        full rationale):
          1. IP Control cache (power-state aware) — wins when this TV is
             paired, unless an art_mode_changed broadcast outranks the reading
             (_art_broadcast_overrides)
          2. device_info PowerState='standby' — TV fully off, art cannot be on
          3. async Art API cache — kept live by art-channel WebSocket events,
             corroborated by SmartThings: on TVs without IP Control, the art
             WebSocket channel can latch onto a False reading (e.g. a
             go_to_standby-like transition) and never receive a follow-up
             event confirming the panel actually came back on. If SmartThings
             (which independently polls the TV) already reports the running
             app as "art", trust that over a local False.
             Trade-off: SmartThings itself lags ~30-45s on every transition,
             so on a genuine exit from Art Mode this can keep reporting "on"
             for up to that long, until SmartThings catches up.
          4. legacy WS artmode_status — fallback before the async API has a value
          5. SmartThings alone — covers the case where the async API has no
             value at all yet (e.g. right after HA startup)
        """
        # A real app visibly in the foreground means the panel is showing that
        # app, not artwork — whatever the art WebSocket channel claims. On 2024
        # Frames that channel is unreliable: it emits spurious
        # art_mode_changed='on' events while an app is actually on screen,
        # which made the switch and media title flap back to "Art Mode" during
        # normal app use. self._running_app is driven by the app's visibility
        # flag, so it is DEFAULT_APP whenever no app is foreground (live TV or
        # Art Mode) and the app id only while that app is genuinely visible.
        # Only while the TV is ON: _get_running_app() — the sole writer that
        # resets this back to DEFAULT_APP — runs exclusively under
        # `state == MediaPlayerState.ON`, and a Frame in Art Mode reports state
        # OFF. So once the panel settles into art, _running_app can no longer be
        # refreshed and keeps whatever it held. A brief power cycle that catches
        # an app in the foreground on the way up therefore latched this veto and
        # pinned art_mode_status to off for as long as the TV stayed in art
        # (#273: measured 13.2 h across ~160 polls, silent, panel showing art the
        # whole time — the veto fires before the panel truth below can be
        # consulted). Gating on ON keeps the 2024-Frame fix intact, since a
        # genuinely visible foreground app only happens while the TV is on.
        if self._state == MediaPlayerState.ON and (
            self._rest_app_id is not None
            or self._running_app not in (None, DEFAULT_APP)
        ):
            return False
        if self._ip_art_mode is not None and not self._ip_art_reading_unreliable():
            override = self._art_broadcast_overrides(self._ip_art_mode_at)
            return self._ip_art_mode if override is None else override
        # Without an IP reading (not paired, the read failing — or, until
        # 8.10.0, the art-mode option off, which then gated the getter too)
        # _ip_art_mode is None, and the value used to come from the WebSocket
        # art channel — which on some Frames never receives the
        # art_mode_changed event and freezes art_mode_status at its
        # pre-transition value for hours (#248: measured 4 stretches of 7-10 h,
        # art shown but the attribute stuck at off). The cached
        # getTVStates.pictureMode is the panel's own truth, refreshed every IP
        # Control poll and independent of that option, so consult it before
        # the WS/SmartThings fallbacks. None = not readable -> fall
        # through unchanged (no IP Control, no snapshot, or TV asleep).
        #
        # Frame TVs only: pictureMode 'Ambient' means artwork on an LS03 Frame,
        # but Samsung's unrelated Ambient Mode on a non-Frame set (e.g. QN90A)
        # reports the same value, and those panels sit in it near-permanently.
        # Without this guard art_mode_status would read 'on' for a TV that has
        # no Art Mode at all (#248). support_art_mode already folds the WS
        # artmode capability and the FrameTVSupport device flag, so it is the
        # right gate; a non-Frame falls through to the previous behaviour.
        #
        # The snapshot is as old as the last poll, though, and the panel can
        # trail an art_mode_changed broadcast: see _art_broadcast_overrides.
        panel_art = self._ip_control_panel_art_cached()
        if (
            panel_art is not None
            and self.support_art_mode != ArtModeSupport.UNSUPPORTED
        ):
            data = getattr(self._get_ip_control_state_coordinator(), "data", None)
            override = self._art_broadcast_overrides(
                data.get("polled_at") if isinstance(data, dict) else None
            )
            return panel_art if override is None else override
        if self._get_device_spec("PowerState") == "standby":
            # Like the IP Control readings above, this is a snapshot and can
            # trail the TV's own art_mode_changed announcement. On a Frame with
            # IP Control the broadcast already outranks a stale reading; a
            # local-only set (no IP Control, no SmartThings) used to fall
            # straight through to this `return False`, so a 'standby' polled
            # moments after an art_mode_changed='on' flipped Art Mode off
            # (#326: broadcast 'on' at 10:42:37.634, PowerState='standby' read
            # at 10:42:37.919, switch and media_player went off). 2019/0.97
            # Frames report 'standby' *while* displaying art, so the reading
            # alone cannot mean "art is off". Past ART_BROADCAST_GRACE the
            # reading is the authority again, which keeps a genuine power-off
            # from being pinned "on" by an old broadcast.
            override = self._art_broadcast_overrides(self._device_info_at)
            if override is None:
                return False
            return override
        # Cloud power-off fallback for TVs without IP Control. SmartThings
        # reports the switch capability as 'on' while the Frame is in Art Mode
        # and 'off' only when it is truly powered off, so STATE_OFF means the
        # panel is off and a stale art-channel WebSocket (which can latch 'on'
        # after a cloud/remote power-off it never witnessed) must not be
        # trusted. Trade-off: SmartThings lags ~30-45s, so powering straight on
        # into Art Mode may briefly read 'off' until the cloud catches up — far
        # better than a permanently stuck 'on'.
        if self._st is not None and self._st.state == STStatus.STATE_OFF:
            # ...but the cloud lags, and the comment above calls that out: a TV
            # powered straight on into Art Mode reads 'off' until SmartThings
            # catches up. When the art channel has announced the transition
            # since this reading was taken, that broadcast is the newer and
            # more local word and must win — exactly as it does over the IP
            # Control snapshots and PowerState above. Measured on a 2020 Frame
            # with no IP Control paired (#12): local power-on at 13:23:03,
            # SmartThings still STATE_OFF at 13:23:08, art_mode_changed='on' at
            # 13:23:10 — yet art_mode_status read off for the next 48 s while
            # the panel displayed art, and the switch flipped itself back off.
            # Past ART_BROADCAST_GRACE the cloud is the authority again, so a
            # real power-off the art channel never witnessed is still caught.
            override = self._art_broadcast_overrides(self._st_state_at)
            if override is None:
                return False
            return override
        if self._device_info_unreachable():
            # Nothing above could decide, so what is left is the art channel's
            # own cache — and that cache is what a Frame latches on when it
            # announces a real standby as art_mode_changed='on'. A set that has
            # stopped answering device info for ART_UNREACHABLE_WINDOW while we
            # do not believe it to be on is off the network, and a panel
            # displaying artwork is not. So the cache does not get to assert
            # 'on' here (#326: after the 22:50:14 standby the cached 'on'
            # survived four minutes, and the switch came back on at 22:54:04
            # off the strength of it alone).
            return False
        art_api = (
            self.hass.data.get(DOMAIN, {}).get(self._entry_id, {}).get(DATA_ART_API)
        )
        if art_api is not None and art_api.art_mode is not None:
            if not art_api.art_mode and self._smartthings_reports_art():
                return True
            return art_api.art_mode
        if self._ws.artmode_status != ArtModeStatus.Unsupported:
            return self._ws.artmode_status == ArtModeStatus.On
        if self._smartthings_reports_art():
            return True
        return None

    @property
    def extra_state_attributes(self):
        """Return the optional state attributes."""
        # Surfaced mainly for troubleshooting: automations/scripts that
        # reference a config entry directly (e.g. homeassistant.reload_config_entry)
        # silently break after a re-pairing changes the entry_id, with no
        # obvious link back to this entity from the error alone.
        data = {ATTR_IP_ADDRESS: self._host, ATTR_CONFIG_ENTRY_ID: self._entry_id}
        if physical_input := self._get_ip_control_input_source():
            data["input_source"] = physical_input

        # Panel resolution as the TV reports it ("3840x2160"). Consumers that
        # send images to the TV (the upload card) use it to avoid pushing more
        # pixels than the panel can show — which the Frame rejects outright —
        # without hardcoding 4K and penalising 8K sets.
        if (info := self._device_info) and (device := info.get("device")):
            if resolution := device.get("resolution"):
                data[ATTR_SCREEN_RESOLUTION] = resolution

        # Art Mode status: delegate to _art_mode_is_on(), the single source of
        # truth (it layers IP Control cache → REST PowerState='standby' →
        # SmartThings switch=off → async Art API → WS artmode_status →
        # SmartThings-reports-art, with the running-app guard on top). This MUST
        # be the same logic the media title and the is_on property use, so the
        # Power / Frame Art switches that mirror this attribute stay consistent
        # with everything else. Previously this block re-implemented a subset
        # that ignored the IP Control cache and the SmartThings power signal,
        # which let a stale art WebSocket pin the switches "on" after the TV was
        # powered off.
        art_status = self._art_mode_is_on()
        if art_status is not None:
            data[ATTR_ART_MODE_STATUS] = STATE_ON if art_status else STATE_OFF
        if self._st:
            picture_mode = self._st.picture_mode
            picture_mode_list = self._st.picture_mode_list
            if picture_mode:
                data[ATTR_PICTURE_MODE] = picture_mode
            if picture_mode_list:
                data[ATTR_PICTURE_MODE_LIST] = picture_mode_list
        if ATTR_PICTURE_MODE not in data:
            # No SmartThings: the shared getTVStates snapshot carries the
            # panel's own picture mode as an OCF name (an HDR variant shown as
            # its mode), and pictureModeControl takes the names listed in
            # PICTURE_MODE_OPTIONS — the same in every menu language. An AI
            # Customisation reading has no OCF name at all and is published as
            # the generated id the TV sent; the select is where that family
            # gets a name (#352).
            if local_mode := self._get_ip_control_picture_mode():
                data[ATTR_PICTURE_MODE] = picture_mode_ip_base(local_mode)
                data[ATTR_PICTURE_MODE_LIST] = list(PICTURE_MODE_OPTIONS)

        # Add Frame Art last result if available
        if hasattr(self, "_frame_art_last_result") and self._frame_art_last_result:
            data["frame_art_last_result"] = self._frame_art_last_result

        return data

    @property
    def media_channel(self):
        """Channel currently playing."""
        if self._state != MediaPlayerState.ON:
            return None

        if local_channel := self._get_ip_control_channel():
            return local_channel

        if self._st:
            if self._st.source in ["digitalTv", "TV"] and self._st.channel != "":
                return self._st.channel

        return None

    @property
    def media_content_type(self):
        """Return the content type of current playing media."""
        if self._state == MediaPlayerState.ON:
            if self._rest_app_id is not None:
                return MediaType.APP
            if self._running_app == DEFAULT_APP:
                if self.media_channel:
                    return MediaType.CHANNEL
                return MediaType.VIDEO
            return MediaType.APP
        return None

    @property
    def app_name(self) -> str | None:
        if self._state != MediaPlayerState.ON:
            return None
        if self._rest_app_id is not None:
            return self._rest_app_name
        if self._running_app not in (None, DEFAULT_APP):
            return self._running_app
        return None

    @property
    def app_id(self):
        """ID of the current running app."""
        if self._state != MediaPlayerState.ON:
            return None

        if self._rest_app_id is not None:
            return self._rest_app_id

        if self._app_list_st and self._running_app != DEFAULT_APP:
            if app := self._app_list_st.get(self._running_app):
                return app

        if self._st:
            if not self._st.channel and self._st.channel_name:
                return self._st.channel_name
        return DEFAULT_APP

    @property
    def state(self):
        """Return the state of the device."""

        # Warning: we assume that after a sending a power off command, the command is successful
        # so for 20 seconds (defined in POWER_OFF_DELAY) the state will be off regardless of the
        # actual state. This is to have better feedback to the command in the UI, but the logic
        # might cause other issues in the future
        if self._power_off_in_progress():
            return MediaPlayerState.OFF

        if (
            self._report_art_mode_as_off
            and self._state == MediaPlayerState.ON
            and self._art_mode_is_on() is True
        ):
            return MediaPlayerState.OFF

        return self._state

    @property
    def source_list(self):
        """List of available input sources."""
        # try to get source list from SmartThings if a custom source list is not defined
        if self._st and self._default_source_used:
            self._get_st_sources()

        self._gen_installed_app_list()
        self._sync_local_input_sources()

        source_list = []
        source_list.extend(list(self._source_list))
        if self._app_list:
            source_list.extend(list(self._app_list))
        if self._channel_list:
            source_list.extend(list(self._channel_list))
        return source_list

    @property
    def channel_list(self):
        """List of available channels."""
        if not self._channel_list:
            return None
        return list(self._channel_list)

    @property
    def source(self):
        """Return the current input source."""
        return self._get_source()

    @property
    def sound_mode(self):
        """Name of the current sound mode: the TV's quick setting, else SmartThings."""
        layer = self._local_sound_mode_layer()
        if layer is not None and layer.current_element is not None:
            return layer.current_element.label
        if self._st:
            return self._st.sound_mode
        return None

    @property
    def sound_mode_list(self):
        """Sound modes offered now: the TV's quick setting, else SmartThings."""
        layer = self._local_sound_mode_layer()
        if layer is not None:
            return [element.label for element in layer.elements]
        if self._st:
            return self._st.sound_mode_list or None
        return None

    @property
    def support_art_mode(self) -> ArtModeSupport:
        """Return if art mode is supported."""
        if self._ws.artmode_status != ArtModeStatus.Unsupported:
            return ArtModeSupport.FULL
        if self._get_device_spec("FrameTVSupport") == "true":
            return ArtModeSupport.PARTIAL
        return ArtModeSupport.UNSUPPORTED

    def _send_wol_packet(self, wol_repeat=None):
        """Send a WOL packet to turn on the TV."""
        if not self._mac:
            self._log.error("MAC address not configured, impossible send WOL packet")
            return False

        if not wol_repeat:
            wol_repeat = self._get_option(CONF_WOL_REPEAT, 1)
        wol_repeat = max(1, min(wol_repeat, MAX_WOL_REPEAT))
        ip_address = self._broadcast or "255.255.255.255"
        send_success = False
        for i in range(wol_repeat):
            if i > 0:
                time.sleep(0.25)
            try:
                send_magic_packet(self._mac, ip_address=ip_address)
                send_success = True
            except socketError as exc:
                self._log.warning(
                    "Failed tentative n.%s to send WOL packet: %s",
                    i,
                    exc,
                )
            except (TypeError, ValueError) as exc:
                self._log.error("Error sending WOL packet: %s", exc)
                return False

        # A successful send used to log nothing at all, so a debug capture
        # could not show whether WOL had been attempted (#319). The packet is
        # fire-and-forget — this records that it left, not that the TV woke.
        if send_success:
            self._log.debug(
                "WOL packet sent to %s via %s (%s time(s))",
                self._mac,
                ip_address,
                wol_repeat,
            )

        return send_success

    async def _async_power_on(self, set_art_mode=False):
        """Turn the media player on."""
        cmd_power_on = "KEY_POWER"
        cmd_power_art = "KEY_POWER"
        if self._report_art_mode_as_off and self._art_mode_is_on() is True:
            if set_art_mode:
                return False
            await self.async_send_command(cmd_power_art)
            return True

        if set_art_mode:
            if self._ws.artmode_status == ArtModeStatus.Off:
                # art mode from on
                await self.async_send_command(cmd_power_art)
                self._state = MediaPlayerState.OFF
                return True

        if self._ws.artmode_status == ArtModeStatus.On:
            if set_art_mode:
                return False
            # power on from art mode
            await self.async_send_command(cmd_power_art)
            return True

        if self.state != MediaPlayerState.OFF:
            return False

        if self._ws.power_on_requested_within(POWER_ON_REPEAT_GUARD):
            self._log.debug(
                "Power on %s: a power-on is already under way; not sending "
                "another power key, which would toggle the TV back off",
                self._host,
            )
            return True

        result = True
        # A WS KEY_POWER only wakes the TV when the remote-control channel can
        # authorize. On some ~2020 Frames it never can — the TV rejects the token
        # on both 8001 and the secure 8002 channel (see samsungws
        # _bump_auth_failure), which trips auth_blocked. KEY_POWER then still
        # reports "sent" (the frame is written) while the TV ignores it with
        # ms.channel.unauthorized, so the set never wakes and the configured
        # wake method below was never reached (measured on Frame chambre
        # 192.168.1.31: art-mode-from-off looped every 20 min, "TV is not
        # reachable"). When the channel is auth-blocked, skip the futile key and
        # go straight to the wake method (WOL/SmartThings/IP), none of which need
        # the remote token.
        key_power_sent = False
        if not self._ws.auth_blocked:
            key_power_sent = await self.async_send_command(cmd_power_on)
            # send_key() reports success as soon as the frame is written, but a
            # Frame that is asleep can answer ms.channel.unauthorized — which
            # arrives asynchronously and never reaches that result. auth_blocked
            # does not catch it either: it needs several consecutive rejections
            # and resets whenever the TV accepts a connection while awake, so it
            # is False on a set that is merely rejecting right now. The channel
            # itself is the honest signal — a rejected one is not connected — so
            # a key sent over a channel that is not up cannot have woken
            # anything, and the configured wake method below must still run.
            # Without this, a reachable-but-rejecting TV (192.168.1.31: KEY_POWER
            # -> unauthorized, every 20 min, zero SmartThings attempts all day)
            # silently skipped it and the Power on method option was dead.
            if key_power_sent and not self._ws.is_connected:
                self._log.debug(
                    "Power on: KEY_POWER was written but the remote channel on "
                    "%s is not connected; using the configured wake method",
                    self._host,
                )
                key_power_sent = False
        turn_on_method = PowerOnMethod(
            self._get_option(CONF_POWER_ON_METHOD, PowerOnMethod.WOL.value)
        )

        # An explicitly configured wake method (SmartThings / IP Control) is
        # honoured on EVERY cold power-on, not only when KEY_POWER failed to
        # "send". KEY_POWER over the WebSocket is no proof a Frame actually woke:
        # the remote channel can read `is_connected` in standby while the panel
        # ignores the key, so the set stays off and the method the user chose
        # never ran (#319: KEY_POWER sent, WS connected, SmartThings wake never
        # fired, TV stayed off). SmartThings Command.ON / IP powerOn are
        # idempotent on an already-waking set, so sending them alongside a key
        # that may or may not have landed is safe. WOL stays the default and is
        # used only when KEY_POWER could not be sent (an auth-blocked or
        # disconnected channel, #12/#273) — that historical path is unchanged.
        # Say which method is about to run. Without this the wake path is
        # invisible in a debug log: a skipped branch logs nothing, and a
        # successful WOL logs nothing either, so two debug captures from the
        # same reporter could not establish whether the configured wake had
        # even been attempted (#319).
        self._log.debug(
            "Power on %s: method=%s, KEY_POWER %s",
            self._host,
            turn_on_method.name,
            "sent" if key_power_sent else "not sent",
        )
        if turn_on_method == PowerOnMethod.SmartThings and self._st:
            self._log.debug("Power on %s: sending SmartThings wake", self._host)
            await self._st.async_turn_on()
        elif turn_on_method == PowerOnMethod.SmartThings:
            # Configured for SmartThings with no client to send it: the entry
            # has no SmartThings/OAuth credential (never linked, or unlinked
            # since). Silently falling through to WOL hid a dead "Power on
            # method" setting, so say it outright — WOL below is a fallback,
            # not what the user asked for.
            self._log.warning(
                "Power on %s: method is SmartThings but this entry has no "
                "SmartThings connection — re-authorise it in the integration "
                "options, or pick another Power on method. Falling back to WOL",
                self._host,
            )
            result = await self.hass.async_add_executor_job(self._send_wol_packet)
        elif turn_on_method == PowerOnMethod.IPControl:
            ip_client = self._get_ip_control_client()
            if ip_client is not None:
                self._log.debug("Power on %s: sending IP Control wake", self._host)
                try:
                    await ip_client.async_power_on()
                except SamsungIPControlError as ex:
                    self._log.warning(
                        "IP Control power-on for %s failed (%s); falling "
                        "back to WOL",
                        self._host,
                        ex,
                    )
                    result = await self.hass.async_add_executor_job(
                        self._send_wol_packet
                    )
            else:
                self._log.debug(
                    "Power on %s: method is IP Control but no client is "
                    "available; falling back to WOL",
                    self._host,
                )
                result = await self.hass.async_add_executor_job(self._send_wol_packet)
        elif not key_power_sent:
            result = await self.hass.async_add_executor_job(self._send_wol_packet)
        else:
            # KEY_POWER landed on a live channel and WOL is the default: the
            # key is the wake. Noted so the log never just stops here.
            self._log.debug(
                "Power on %s: KEY_POWER was sent on a live channel; no "
                "further wake needed",
                self._host,
            )

        if result:
            self._state = MediaPlayerState.OFF
            self._end_of_power_off = None
            self._ws.set_power_on_request(set_art_mode)

        return result

    async def _async_turn_on(self, set_art_mode=False):
        """Turn the media player on."""
        self._delayed_set_source = None
        if not await self._async_power_on(set_art_mode):
            return False
        if self._state != MediaPlayerState.OFF:
            return True

        await self._async_switch_entity(not set_art_mode)

        return True

    async def async_turn_on(self):
        """Turn the media player on."""
        await self._async_turn_on()

    async def async_set_art_mode(self):
        """Turn the media player on setting in art mode."""
        if self._report_art_mode_as_off and self._art_mode_is_on() is True:
            return
        if (
            self._state == MediaPlayerState.ON
            and self.support_art_mode == ArtModeSupport.PARTIAL
        ):
            await self.async_send_command("KEY_POWER")
        elif self.support_art_mode == ArtModeSupport.FULL:
            await self._async_turn_on(True)

    def _turn_off(self):
        """Turn off media player."""
        if self._power_off_in_progress():
            return False

        cmd_power_off = "KEY_POWER"
        cmd_power_art = "KEY_POWER"
        self._ws.set_power_off_request()
        if self._state == MediaPlayerState.ON:
            if self.support_art_mode == ArtModeSupport.UNSUPPORTED:
                self.send_command(cmd_power_off)
            else:
                self.send_command(f"{cmd_power_art},3000")
        elif self._ws.artmode_status == ArtModeStatus.On:
            self.send_command(f"{cmd_power_art},3000")
        else:
            return False

        self._end_of_power_off = dt_util.utcnow() + timedelta(seconds=POWER_OFF_DELAY)

        return True

    async def async_turn_off(self):
        """Turn the media player off.

        IP Control powerOff first when it is paired: a real standby from TV
        or Art Mode, confirmed by reading the power state back — the same
        order the power switch uses. Then, on a Frame, SmartThings REST
        switch/off, which also powers off from either state. The WS KEY_POWER
        hold is the last resort: on 2024+ Frames it only toggles between TV
        and Art Mode and never reaches standby (#437).
        """
        ip_result = await self._async_ip_control_turn_off()
        if ip_result is PowerOffResult.OFF:
            return

        if (
            not self._st
            and self.support_art_mode != ArtModeSupport.UNSUPPORTED
            and self._get_ip_control_client() is None
            and not self._warned_ws_only_frame_power_off
        ):
            self._warned_ws_only_frame_power_off = True
            self._log.warning(
                "Turning off with neither IP Control nor SmartThings: only the "
                "remote's KEY_POWER is left, and on 2024 and newer Frames it "
                "switches between TV and Art Mode instead of going to standby. "
                "Pair IP Control (Reconfigure → IP Control) for a real, "
                "confirmed power off"
            )

        if self._st and self.support_art_mode != ArtModeSupport.UNSUPPORTED:
            try:
                await self._st.async_turn_off()
                self._ws.set_power_off_request()
                self._end_of_power_off = dt_util.utcnow() + timedelta(
                    seconds=POWER_OFF_DELAY
                )
                await self._async_switch_entity(False)
                return
            except Exception:
                self._log.debug("SmartThings turn_off failed, falling back to WS")

        if ip_result is PowerOffResult.UNKNOWN:
            # Re-validated before any KEY_POWER (#542): the TV accepted the
            # powerOff and never said it was still on. A TV entering standby
            # stops answering, and a KEY_POWER would switch it back on.
            self._log.warning(
                "IP Control power off was accepted, then the TV neither "
                "confirmed standby nor reported being on; treating it as off "
                "and not sending KEY_POWER, which would switch it back on"
            )
            self._mark_powered_off()
            await self._async_switch_entity(False)
            return

        result = await self.hass.async_add_executor_job(self._turn_off)
        if result:
            await self._async_switch_entity(False)

    def _mark_powered_off(self) -> None:
        """Record a power-off we sent, for the state machine's grace window."""
        self._ws.set_power_off_request()
        self._end_of_power_off = dt_util.utcnow() + timedelta(seconds=POWER_OFF_DELAY)

    async def _async_ip_control_turn_off(self) -> PowerOffResult | None:
        """Power off over IP Control; None when it could not be used or failed.

        ``powerControl`` powerOff is a real standby from TV or Art Mode, unlike
        a KEY_POWER that a Frame reads as TV <-> Art Mode. OFF means handled.
        STILL_ON or None fall back to SmartThings / the remote, as the power
        switch does. UNKNOWN (accepted, then no clear powerOn) may still go to
        SmartThings, whose off is a real standby, but never to KEY_POWER.
        """
        client = self._get_ip_control_client()
        if client is None:
            return None
        if self._power_off_in_progress():
            return PowerOffResult.OFF
        sent_at = time.monotonic()
        try:
            result = await async_power_off(
                client,
                standby_announced=lambda: self._standby_announced_since(sent_at),
            )
        except SamsungIPControlError as ex:
            self._log.debug("IP Control power off failed (%s); falling back", ex)
            return None
        if result is not PowerOffResult.OFF:
            self._log.debug("IP Control power off not confirmed (%s)", result)
            return result

        self._mark_powered_off()
        await self._async_switch_entity(False)
        self._log.debug("Turned off via IP Control")
        return result

    def _standby_announced_since(self, mark: float) -> bool:
        """Whether the TV announced go_to_standby after ``mark`` (monotonic)."""
        art_api = getattr(self, "_art_api", None)
        heard = getattr(art_api, "standby_last_broadcast", None)
        return heard is not None and heard >= mark

    async def async_toggle(self):
        """Toggle the power on the media player.

        With "Toggle Art Mode on Power" set on a Frame, toggle switches between
        TV and Art Mode instead of powering off, like a short press of the Frame
        remote's power button: from Art Mode it goes back to the TV, while
        watching it goes to Art Mode. From standby it still turns the TV on.
        Art Mode is looked up first because, with "Report media player off in
        Art Mode", the state reads off while the art is showing.
        """
        if self.support_art_mode != ArtModeSupport.UNSUPPORTED and self._get_option(
            CONF_TOGGLE_ART_MODE, False
        ):
            if self._art_mode_is_on() is True:
                await self._async_leave_art_mode_for_toggle()
                return
            if self.state == MediaPlayerState.ON:
                await self.async_set_art_mode()
                return
        await super().async_toggle()

    async def _async_leave_art_mode_for_toggle(self) -> None:
        """Go from Art Mode back to the TV for the symmetric power toggle."""
        if self.support_art_mode == ArtModeSupport.PARTIAL:
            # No art channel to write to: a short KEY_POWER is the Frame's own
            # TV <-> Art Mode toggle.
            await self.async_send_command("KEY_POWER")
            return
        result = await self.async_art_set_artmode(False)
        if "error" in result:
            self._log.warning("Toggle: could not leave Art Mode (%s)", result["error"])

    async def async_volume_up(self):
        """Volume up the media player."""
        if self._state != MediaPlayerState.ON:
            return
        if not await self._async_ip_control_volume_step(up=True):
            await self.async_send_command("KEY_VOLUP")
        self._schedule_ip_state_readback()
        if self._apply_external_audio_feedback():
            return
        if self.volume_level is not None:
            self._attr_volume_level = min(1.0, self.volume_level + 0.01)

    async def async_volume_down(self):
        """Volume down media player."""
        if self._state != MediaPlayerState.ON:
            return
        if not await self._async_ip_control_volume_step(up=False):
            await self.async_send_command("KEY_VOLDOWN")
        self._schedule_ip_state_readback()
        if self._apply_external_audio_feedback():
            return
        if self.volume_level is not None:
            self._attr_volume_level = max(0.0, self.volume_level - 0.01)

    async def _async_ip_control_volume_step(self, *, up: bool) -> bool:
        """Step volume via IP Control's ``volumeUpDnControl``, if paired.

        Returns ``True`` on success so the caller skips the WebSocket
        ``KEY_VOLUP``/``KEY_VOLDOWN`` fallback. ``volumeUpDnControl`` is
        relative-only (no absolute level over IP Control on Frame 2024/2025),
        matching the WS keys it replaces.
        """
        client = self._get_ip_control_client()
        if client is None:
            return False
        try:
            if up:
                await client.async_volume_up()
            else:
                await client.async_volume_down()
            return True
        except SamsungIPControlError as ex:
            self._log.debug(
                "IP Control volume step failed (%s); falling back to WebSocket",
                ex,
            )
            return False

    async def async_mute_volume(self, mute):
        """Set mute state."""
        await self._async_mute_volume(mute)
        self._schedule_ip_state_readback()

    async def _async_mute_volume(self, mute):
        """Set mute state, without the read-back."""
        if self._state != MediaPlayerState.ON:
            return

        # Use the optimistic value to avoid sending the same mute toggle twice.
        if (
            self._attr_is_volume_muted is not None
            and mute == self._attr_is_volume_muted
        ):
            return

        # With an external receiver/soundbar, the TV remote's KEY_MUTE is
        # relayed to the external audio device over HDMI-CEC/ARC/eARC.
        # An explicit IP Control muteControl state is not equally reliable
        # with external audio, so use the same toggle path as the physical
        # remote. The state guard above ensures we only toggle when needed.
        if self._speaker_output_is_internal() is False:
            await self.async_send_command("KEY_MUTE")

            if self.is_volume_muted is not None:
                self._attr_is_volume_muted = mute

            return

        # Internal speakers retain the existing IP Control behaviour, with
        # WebSocket KEY_MUTE as fallback.
        client = self._get_ip_control_client()
        sent_via_ip_control = False

        if client is not None:
            try:
                await client.async_set_mute(mute)
                sent_via_ip_control = True
            except SamsungIPControlError as ex:
                self._log.debug(
                    "IP Control mute failed (%s); falling back to WebSocket",
                    ex,
                )

        if not sent_via_ip_control:
            await self.async_send_command("KEY_MUTE")

        if self.is_volume_muted is not None:
            self._attr_is_volume_muted = mute

    async def async_set_volume_level(self, volume):
        """Set the volume level."""
        await self._async_set_volume_level(volume)
        self._schedule_ip_state_readback()

    async def _async_set_volume_level(self, volume):
        """Set the volume level, without the read-back."""
        if self._state != MediaPlayerState.ON:
            return

        if self.volume_level is None:
            return

        target = int(volume * 100)
        speaker_internal = self._speaker_output_is_internal()

        # Prefer directVolumeControl whenever the capability has not already
        # been ruled out for this IP Control client.
        client = self._get_ip_control_client()

        if client is not None and self._ip_absolute_volume_supported is not False:
            try:
                applied = await client.async_set_volume(target)
            except SamsungIPControlUnsupportedError as ex:
                self._note_ip_volume_unsupported(ex)
            except SamsungIPControlError as ex:
                self._log.debug(
                    "IP Control absolute-volume set failed (%s); "
                    "using the existing fallback when possible",
                    ex,
                )
            else:
                self._ip_absolute_volume_supported = True
                self._attr_volume_level = applied / 100
                return

        # Without confirmed local absolute-volume support, retain the 8.7.0
        # protection for external receivers/soundbars.
        if speaker_internal is False:
            self._log.warning(
                "volume_set ignored: the TV's speaker output is external "
                "(receiver/soundbar) and IP Control absolute volume is not "
                "available — use volume_up/volume_down instead"
            )
            return

        # Internal speakers retain the existing SmartThings/UPnP behaviour.
        if self._st and self._setvolumebyst:
            await self._st.async_send_command("setvolume", target)
        else:
            await self._upnp.async_set_volume(target)

        self._attr_volume_level = target / 100

    def media_play_pause(self):
        """Simulate play pause media player."""
        if self._playing:
            self.media_pause()
        else:
            self.media_play()

    def media_play(self):
        """Send play command."""
        self._playing = True
        self.send_command("KEY_PLAY")

    def media_pause(self):
        """Send media pause command to media player."""
        self._playing = False
        self.send_command("KEY_PAUSE")

    def media_stop(self):
        """Send media pause command to media player."""
        self._playing = False
        self.send_command("KEY_STOP")

    def media_next_track(self):
        """Send next track command: next channel on live TV, else fast-forward."""
        if self._is_on_tuner():
            self.send_command("KEY_CHUP")
        else:
            self.send_command("KEY_FF")

    def media_previous_track(self):
        """Send the previous track command: previous channel on live TV, else rewind."""
        if self._is_on_tuner():
            self.send_command("KEY_CHDOWN")
        else:
            self.send_command("KEY_REWIND")

    async def _async_open_browser(self, url: str) -> bool:
        """Open URL using IP Control, falling back to the remote's launch.

        Only IP Control (``directAccessControl`` / ``webBrowser``) hands the
        URL to the browser on current sets. The remote's ``ed.apps.launch``
        with the URL is still sent, as older sets load the URL that way, but
        on 2023-2025 Frames it opens nothing (measured, #525). When it did not
        bring the browser up, the browser is opened on its home page over the
        REST API and a notification says why the URL could not be passed.
        """
        reason, detail = REASON_NOT_PAIRED, None
        ip_client = self._get_ip_control_client()

        if ip_client is not None:
            try:
                await ip_client.async_open_browser(url)
                # Name the URL we asked for: the TV confirms only that the
                # browser was launched (its getter returns applicationName and
                # never the current page), so a "it opened the wrong page"
                # report is only diagnosable if the log says what we requested.
                self._log.info(
                    "Browser launched via IP Control at %s; the TV does not "
                    "report which URL it actually opened",
                    url,
                )
                clear_browser_url_notice(self.hass, self._entry_id)
                return True

            except SamsungIPControlError as ex:
                reason, detail = REASON_REFUSED, str(ex)
                self._log.debug(
                    "IP Control browser launch failed (%s); "
                    "falling back to the remote's launch",
                    ex,
                )

        _, was_visible = await self._async_browser_app_status()
        sent = await self.async_send_command(url, CMD_OPEN_BROWSER)
        await asyncio.sleep(BROWSER_SHOW_DELAY)
        app_id, visible = await self._async_browser_app_status()
        if sent and visible and not was_visible:
            # The remote's launch brought the browser up: an older set that
            # still takes the URL this way.
            return True

        opened = visible or await self._async_launch_browser_home(app_id)
        self._log.warning(
            "Could not pass %s to the TV browser (%s); %s",
            url,
            (
                "IP Control refused it"
                if reason == REASON_REFUSED
                else "IP Control is not paired"
            ),
            (
                "the browser is open on its home page"
                if opened
                else "the browser could not be opened either"
            ),
        )
        notify_browser_url_not_passed(
            self.hass,
            self._entry_id,
            self._device_title(),
            url,
            reason,
            detail,
            opened,
        )
        return opened

    async def _async_browser_app_status(self) -> tuple[str | None, bool]:
        """The browser web-app id this TV has, and whether it is on screen.

        Read over the REST API; ``(None, False)`` when no known id answers
        (the TV is off, or it has another browser id).
        """
        cached = getattr(self, "_browser_app_id", None)
        candidates = (cached,) if cached else BROWSER_APP_IDS
        for app_id in candidates:
            try:
                status = await self._rest_api.async_rest_app_status(app_id)
            except Exception as ex:  # noqa: BLE001
                self._log.debug("Browser %s status not readable: %s", app_id, ex)
                continue
            if isinstance(status, dict) and status.get("id") == app_id:
                self._browser_app_id = app_id
                return app_id, status.get("visible") is True
        if cached:
            # The cached id no longer answers (a firmware update): look again.
            self._browser_app_id = None
            return await self._async_browser_app_status()
        return None, False

    async def _async_launch_browser_home(self, app_id: str | None) -> bool:
        """Open the browser without a URL over the REST API; True when it ran."""
        for target in (*((app_id,) if app_id else ()), BROWSER_APP_ALIAS):
            try:
                result = await self._rest_api.async_rest_app_run(target)
            except Exception as ex:  # noqa: BLE001
                self._log.debug("Browser %s REST launch failed: %s", target, ex)
                continue
            if result is True:
                return True
        return False

    async def _async_ip_control_source(
        self, source_key: str, *, verify: bool = False
    ) -> bool:
        """Select an input source through local Samsung IP Control."""
        input_source = source_key.removeprefix("IP_")
        if not input_source:
            self._log.error("Invalid IP Control source command: %s", source_key)
            return False

        client = self._get_ip_control_client()
        if client is None:
            self._log.error(
                "IP Control is not paired or is disabled. Command not sent: %s",
                source_key,
            )
            return False

        source_written = False
        try:
            selected_source = await client.async_set_input_source(input_source)
            source_written = True
            if verify:
                await asyncio.sleep(ST_FALLBACK_VERIFY_DELAY)
                states = await client.async_get_tv_states()
                if states.get("inputSource") != input_source:
                    self._log.debug("Local input command was not confirmed")
                    return False
                self._ip_input_source_supported = True
        except SamsungIPControlUnsupportedError as ex:
            if (
                not source_written
                and self._ip_input_source_supported is None
                and not self._panel_may_be_ambient()
            ):
                self._ip_input_source_supported = False
            self._log.debug("IP Control input source is unavailable: %s", ex)
            return False
        except SamsungIPControlError as ex:
            log = self._log.debug if verify else self._log.error
            log("IP Control input source %s failed: %s", input_source, ex)
            return False

        # Keep media_player.source and the existing diagnostic input-source
        # sensor in sync immediately. The next coordinator poll will confirm the
        # physical state; no extra JSON-RPC request is needed here.
        self._ip_input_source = selected_source
        coordinator = self._get_ip_control_state_coordinator()
        if coordinator is not None:
            current_data = getattr(coordinator, "data", None)
            updated_data = dict(current_data) if isinstance(current_data, dict) else {}
            current_tv = updated_data.get("tv")
            tv_states = dict(current_tv) if isinstance(current_tv, dict) else {}
            tv_states["inputSource"] = selected_source
            updated_data["tv"] = tv_states
            updated_data["powered_off"] = False
            set_updated_data = getattr(coordinator, "async_set_updated_data", None)
            if callable(set_updated_data):
                set_updated_data(updated_data)

        self._log.debug("IP Control input source selected: %s", selected_source)
        return True

    async def _async_ip_control_picture_mode(
        self, picture_mode: str, mode_id: str = ""
    ) -> bool:
        """Set the picture mode through local IP Control; True when applied.

        Silent False — never raises — when IP Control is not paired, the mode
        has no IP Control name, or the TV refuses it, so the caller can carry
        on with SmartThings and the WS key as before.
        """
        client = self._get_ip_control_client()
        if client is None:
            return False

        ip_value = picture_mode_ip_value(picture_mode, mode_id)
        if ip_value is None:
            self._log.debug(
                "No IP Control value for picture mode '%s' (id=%s)",
                picture_mode,
                mode_id or "unknown",
            )
            return False

        try:
            applied = await client.async_set_picture_mode(
                ip_value,
                picture_mode_ip_variant(ip_value, self._get_ip_control_picture_mode()),
            )
        except SamsungIPControlError as ex:
            self._log.debug(
                "IP Control picture mode %s not applied (%s); trying the "
                "SmartThings/WS path",
                ip_value,
                ex,
            )
            return False

        # Mirror the change into the shared getTVStates snapshot so the
        # picture-mode sensor follows at once rather than on the next poll.
        coordinator = self._get_ip_control_state_coordinator()
        if coordinator is not None:
            current_data = getattr(coordinator, "data", None)
            updated_data = dict(current_data) if isinstance(current_data, dict) else {}
            current_tv = updated_data.get("tv")
            tv_states = dict(current_tv) if isinstance(current_tv, dict) else {}
            tv_states["pictureMode"] = applied
            updated_data["tv"] = tv_states
            updated_data["powered_off"] = False
            set_updated_data = getattr(coordinator, "async_set_updated_data", None)
            if callable(set_updated_data):
                set_updated_data(updated_data)

        self._log.debug("IP Control picture mode selected: %s", applied)
        return True

    async def _async_send_keys(self, source_key):
        """Send key / chained keys."""
        prev_wait = True

        if "+" in source_key:
            all_source_keys = source_key.split("+")
            for this_key in all_source_keys:
                if this_key.isdigit():
                    prev_wait = True
                    await asyncio.sleep(
                        min(
                            max((int(this_key) / 1000), KEYPRESS_MIN_DELAY),
                            KEYPRESS_MAX_DELAY,
                        )
                    )
                else:
                    # put a default delay between key if set explicit
                    if not prev_wait:
                        await asyncio.sleep(KEYPRESS_DEFAULT_DELAY)
                    prev_wait = False
                    if this_key.startswith("IP_"):
                        if not await self._async_ip_control_source(this_key):
                            return False
                    elif this_key.startswith("ST_"):
                        sent = await self._smartthings_keys(this_key)
                        if not sent and (
                            this_key == "ST_TV" or this_key.startswith("ST_HDMI")
                        ):
                            # Later keys must not land on the previous input.
                            return False
                    else:
                        await self.async_send_command(this_key)

            return True

        if source_key.startswith("IP_"):
            return await self._async_ip_control_source(source_key)

        if source_key.startswith("ST_"):
            return await self._smartthings_keys(source_key)

        return await self.async_send_command(source_key)

    def _tuner_source_name(self) -> str | None:
        """Return the source list entry that selects the TV tuner, if any."""
        if not self._source_list:
            return None
        for name, key in self._source_list.items():
            if key in ("ST_TV", "KEY_TV", "KEY_DTV") or (
                isinstance(name, str) and name.casefold() in TUNER_INPUT_SOURCES
            ):
                return name
        return None

    def _is_on_tuner(self) -> bool:
        """Return True when the TV is showing its tuner (live TV).

        media_channel alone is not enough: neither IP Control nor SmartThings
        always reports a channel number, even on the tuner (#452), and without
        one next/previous used to send FF/REWIND, which do nothing on live TV.
        """
        if self._state != MediaPlayerState.ON or self._running_app != DEFAULT_APP:
            return False
        if self._rest_app_id is not None:
            return False
        if self.media_channel:
            return True
        tuner = self._tuner_source_name()
        return tuner is not None and self._source == tuner

    def _resolve_channel_name(self, channel: str) -> str | None:
        """Map a channel name ("Rai 1", "RAI1") to its channel_list value.

        Voice assistants send the channel by name (#452). Matched ignoring case,
        spaces and punctuation, so "Rai 1", "RAI1" and "rai-1" are the same.
        """
        if not self._channel_list:
            return None

        def _norm(value: str) -> str:
            return "".join(ch for ch in value.casefold() if ch.isalnum())

        wanted = _norm(channel)
        if not wanted:
            return None
        for name, value in self._channel_list.items():
            if _norm(str(name)) == wanted:
                return str(value)
        return None

    async def _async_set_channel_source(self, channel_source=None):
        """Select the source for a channel.

        Raises instead of only logging, so a channel change that cannot happen
        is visible to its caller (#452): Alexa and scripts used to get "OK"
        while the TV did nothing.
        """

        if not channel_source:
            if self._running_app == DEFAULT_APP:
                return True
            # A bare channel number (as voice assistants send it) while an app
            # is running: switch to the tuner first instead of failing (#452).
            if not (channel_source := self._tuner_source_name()):
                raise ServiceValidationError(
                    f"Cannot change channel while {self._running_app} is running: "
                    "no TV tuner source in the source list"
                )
            self._log.debug(
                "Channel without source while %s is running: switching to %s",
                self._running_app,
                channel_source,
            )

        if self._source == channel_source:
            return True

        if channel_source not in self._source_list:
            raise ServiceValidationError(
                f"Invalid channel source: {channel_source} (not in the source list)"
            )

        await self.async_select_source(channel_source)
        if self._source != channel_source:
            raise HomeAssistantError(
                f"Could not switch to the channel source {channel_source}"
            )
        await asyncio.sleep(3)

        return True

    async def _async_set_channel(self, channel):
        """Set a specific channel."""

        channel = str(channel).strip()
        if not channel.startswith("http") and not channel.split("@")[0].isdigit():
            # Voice assistants send the channel by name ("Rai 1"): look it up in
            # the channel list ("Rai 1" -> "1@TV"). Resolved before the URL test,
            # so a name that maps to a stream URL works too (#452).
            if resolved := self._resolve_channel_name(channel):
                self._log.debug("Channel name %s resolved to %s", channel, resolved)
                channel = resolved

        if channel.startswith("http"):
            await self.async_play_media(MediaType.URL, channel)
            return True

        channel_cmd = channel.split("@")
        channel_no = channel_cmd[0]
        channel_source = None
        if len(channel_cmd) > 1:
            channel_source = channel_cmd[1]

        try:
            cv.positive_int(channel_no)
        except vol.Invalid as ex:
            raise ServiceValidationError(
                f"Unknown channel {channel!r}: use a channel number, or a name "
                "from the channel list in the integration options"
            ) from ex

        if not await self._async_set_channel_source(channel_source):
            return False

        if self._st:
            return await self._smartthings_keys(f"ST_CH{channel_no}")

        def send_digit():
            for digit in channel_no:
                self.send_command("KEY_" + digit)
                time.sleep(KEYPRESS_DEFAULT_DELAY)
            self.send_command("KEY_ENTER")

        await self.hass.async_add_executor_job(send_digit)
        return True

    async def _async_launch_app(self, app_data, meta_data=None):
        """Launch app with different methods."""

        method = ""
        app_cmd = app_data.split("@")
        app_id = app_cmd[0]
        if self._app_list:
            if app_id_from_list := self._app_list.get(app_id):
                app_id = app_id_from_list
        # Kept before the meta-data suffix below, because the REST status
        # check wants the app id on its own.
        bare_app_id = app_id
        if meta_data:
            app_id += f",,{meta_data}"
            method = CMD_RUN_APP_REMOTE
        elif len(app_cmd) > 1:
            req_method = app_cmd[1].strip()
            if req_method in (CMD_RUN_APP, CMD_RUN_APP_REMOTE, CMD_RUN_APP_REST):
                method = req_method

        if not method:
            app_launch_method = AppLaunchMethod(
                self._get_option(CONF_APP_LAUNCH_METHOD, AppLaunchMethod.Standard.value)
            )

            if app_launch_method == AppLaunchMethod.Remote:
                method = CMD_RUN_APP_REMOTE
            elif app_launch_method == AppLaunchMethod.Rest:
                method = CMD_RUN_APP_REST
            else:
                method = CMD_RUN_APP

        if (
            not meta_data
            and len(app_cmd) == 1
            and await self._async_local_app(bare_app_id)
        ):
            return

        await self.async_send_command(app_id, method)

        if method != CMD_RUN_APP_REST and not self._app_launch_ignored_logged:
            self.hass.async_create_task(
                self._async_check_app_launched(bare_app_id, method)
            )

    async def _async_launch_app_with_data(self, app_data: str, launch_data) -> None:
        """Launch an app with deep-link data (``extra.launch_data``, #518).

        The data go to the TV as ``params.data`` of ``ms.application.start``,
        unchanged: which keys an app reads is up to that app, the integration
        knows none of them. Only that launch carries data, so the REST and
        remote launch methods are refused rather than silently dropping it.
        Whether an app that is already open handles a new deep link is also up
        to the app.
        """
        if not isinstance(launch_data, dict):
            raise ServiceValidationError(
                "extra.launch_data must be a mapping, for example {id: '11077'}"
            )
        app_cmd = app_data.split("@")
        app_id = app_cmd[0].strip()
        if len(app_cmd) > 1 and app_cmd[1].strip() != CMD_RUN_APP:
            raise ServiceValidationError(
                "Launch data is sent with the WebSocket launch "
                f"(ms.application.start): '@{app_cmd[1].strip()}' cannot carry it"
            )
        if self._app_list and (app_id_from_list := self._app_list.get(app_id)):
            app_id = app_id_from_list
        if self.state != MediaPlayerState.ON:
            raise HomeAssistantError("The TV must be on to launch an app with data")
        if not await self.hass.async_add_executor_job(
            partial(self._ws.run_app, app_id, launch_data=launch_data)
        ):
            raise HomeAssistantError(
                f"Could not send the launch of {app_id} with its data: the "
                "TV's control channel is not connected"
            )

    async def _async_check_app_launched(self, app_id: str, method: str) -> None:
        """Say so once when a launch left the app closed (#351).

        Nothing in either WebSocket launch reports failure: the TV accepts the
        message and may do nothing, and the only earlier sign was the app
        quietly disappearing from the player a poll later. Reading the app's
        own REST status turns that into one actionable line.

        Deliberately quiet unless the TV says, more than once, that the app is
        closed: an unreadable status or a missing ``visible`` is no verdict,
        and a wrong warning here would send users changing a working option.
        """
        for delay in APP_LAUNCH_VERIFY_DELAYS:
            await asyncio.sleep(delay)
            try:
                status = await self._rest_api.async_rest_app_status(app_id)
            except Exception as ex:  # noqa: BLE001 - best-effort diagnostic
                self._log.debug(
                    "Could not read the REST status of app %s after a %s launch: %s",
                    app_id,
                    method,
                    ex,
                )
                return
            visible = status.get("visible") if isinstance(status, dict) else None
            if visible is None:
                self._log.debug(
                    "App %s reports no 'visible' status after a %s launch, so "
                    "whether it came up cannot be told from here",
                    app_id,
                    method,
                )
                return
            if visible:
                return

        if self._app_launch_ignored_logged:
            return
        self._app_launch_ignored_logged = True
        self._log.warning(
            "The TV accepted the %s launch of app %s but the app never came "
            "up: its REST status still reported it closed %.0f s later. Some "
            "sets, 2026 Frames among them, accept both WebSocket launch "
            "methods and ignore them. Set this TV's 'App launch method' "
            "option to REST, or send a single app that way with "
            "media_player.play_media and media_content_id "
            "'<app name>@run_app_rest'. Logged once per reload",
            APP_LAUNCH_METHOD_NAMES.get(method, method),
            app_id,
            sum(APP_LAUNCH_VERIFY_DELAYS),
        )

    def _get_youtube_app_id(self):
        """Search youtube app id used to launch video."""
        if self._yt_app_id is not None:
            return len(self._yt_app_id) > 0
        if not self._app_list:
            return False
        self._yt_app_id = ""
        for app_name, app_id in self._app_list.items():
            if app_name.casefold().find("youtube") >= 0:
                if not self._yt_app_id:
                    self._yt_app_id = app_id
            if app_id in YT_APP_IDS:
                self._yt_app_id = app_id
                break

        self._log.debug("YouTube App ID: %s", self._yt_app_id or "not found")
        return len(self._yt_app_id) > 0

    def _get_youtube_video_id(self, url):
        """Try to get youtube video id from url."""
        url_parsed = urlparse(url)
        url_host = str(url_parsed.hostname).casefold()
        url_path = url_parsed.path
        if url_host.find("youtube") < 0:
            self._log.debug("URL not related to Youtube")
            return None

        video_id = None
        url_query = parse_qs(url_parsed.query)
        if YT_VIDEO_QS in url_query:
            video_id = url_query[YT_VIDEO_QS][0]
        elif url_path and str(url_path).casefold().startswith(YT_SVIDEO):
            video_id = url_path[len(YT_SVIDEO) :]

        if not video_id:
            self._log.warning("Youtube video ID not found in url: %s", url)
            return None

        if not self._get_youtube_app_id():
            self._log.warning("Youtube app ID not available, configure in apps list")
            return None

        self._log.debug("Youtube video ID: %s", video_id)
        return video_id

    def _cast_youtube_video(self, video_id: str, enqueue: MediaPlayerEnqueue):
        """
        Cast a youtube video using samsungcast library.
        This method is sync and must run in job executor.
        """
        if enqueue == MediaPlayerEnqueue.PLAY:
            self._cast_api.play_video(video_id)
        elif enqueue == MediaPlayerEnqueue.NEXT:
            self._cast_api.play_next(video_id)
        elif enqueue == MediaPlayerEnqueue.ADD:
            self._cast_api.add_to_queue(video_id)
        elif enqueue == MediaPlayerEnqueue.REPLACE:
            self._cast_api.clear_queue()
            self._cast_api.play_video(video_id)

    async def _async_play_youtube_video(
        self, video_id: str, enqueue: MediaPlayerEnqueue
    ):
        """Play a YouTube video using YouTube app."""
        run_app_id = None
        if self._running_app != DEFAULT_APP:
            run_app_id = self._app_list.get(self._running_app)

        # launch youtube app if not running
        if run_app_id != self._yt_app_id:
            await self._async_launch_app(self._yt_app_id)
            await asyncio.sleep(3)  # we wait for YouTube app to start

        await self.hass.async_add_executor_job(
            self._cast_youtube_video, video_id, enqueue
        )

    async def async_play_media(
        self, media_type: MediaType | str, media_id: str, **kwargs
    ):
        """Support running different media type command."""
        enqueue: MediaPlayerEnqueue | None = kwargs.get(ATTR_MEDIA_ENQUEUE)

        if media_source.is_media_source_id(media_id):
            media_type = MediaType.URL
            play_item = await media_source.async_resolve_media(self.hass, media_id)
            media_id = play_item.url
        else:
            media_type = media_type.lower()

        if media_type in [MEDIA_TYPE_BROWSER, MediaType.URL]:
            media_id = async_process_play_media_url(self.hass, media_id)
            try:
                cv.url(media_id)
            except vol.Invalid:
                self._log.error('Media ID must be a valid url (ex: "http://"')
                return

        # Type channel
        if media_type == MediaType.CHANNEL:
            await self._async_set_channel(media_id)

        # Launch an app
        elif media_type == MediaType.APP:
            extra = kwargs.get(ATTR_MEDIA_EXTRA) or {}
            if (launch_data := extra.get("launch_data")) is not None:
                await self._async_launch_app_with_data(media_id, launch_data)
            else:
                await self._async_launch_app(media_id)

        # Send custom key
        elif media_type == MEDIA_TYPE_KEY:
            try:
                cv.string(media_id)
            except vol.Invalid:
                self._log.error('Media ID must be a string (ex: "KEY_HOME"')
                return

            await self._async_send_keys(media_id)

        # Open url or youtube app
        elif media_type == MediaType.URL:
            if enqueue and (video_id := self._get_youtube_video_id(media_id)):
                await self._async_play_youtube_video(video_id, enqueue)
                return

            if await self._upnp.async_set_current_media(media_id):
                self._playing = True
                return

            await self._async_open_browser(media_id)

        # Open url in browser
        elif media_type == MEDIA_TYPE_BROWSER:
            await self._async_open_browser(media_id)

        # Trying to make stream component work on TV
        elif media_type == "application/vnd.apple.mpegurl":
            if await self._upnp.async_set_current_media(media_id):
                self._playing = True

        elif media_type == MEDIA_TYPE_TEXT:
            await self.async_send_command(media_id, CMD_SEND_TEXT)

        else:
            raise NotImplementedError(f"Unsupported media type: {media_type}")

    async def async_browse_media(self, media_content_type=None, media_content_id=None):
        """Implement the websocket media browsing helper."""
        return await media_source.async_browse_media(self.hass, media_content_id)

    async def _async_wake_for_source_switch(self, source, source_key) -> None:
        """Wake the panel from Art Mode before sending a source-switch key.

        2024+ Frame panels ignore HDMI/source keys while in Art Mode, so we
        send KEY_HOME first (matching the manual "home, wait, source"
        workaround). The art state is gated on ``is not False`` rather than a
        plain truthiness check: on 2024 Frames ``_art_mode_is_on()`` can return
        None/stale-False even while artwork is on screen (the art WebSocket
        channel is unreliable there), and skipping the wake makes the TV reject
        the source key with an on-screen "not available" error. Frame TVs only,
        so a non-Frame source switch is never burdened with an extra HOME press.
        """
        art_on = self._art_mode_is_on()
        is_frame = self._frame_tv_supported or art_on is not None
        wake = art_on is True or (is_frame and art_on is not False)
        self._log.debug(
            "Source switch to '%s' (key=%s): art_mode_is_on=%s, frame=%s, wake=%s",
            source,
            source_key,
            art_on,
            is_frame,
            wake,
        )
        if wake:
            self._log.debug(
                "Waking panel from Art Mode with KEY_HOME before source switch"
            )
            await self.async_send_command("KEY_HOME")
            await asyncio.sleep(SOURCE_WAKE_DELAY)

    def _art_write_guard(self):
        """The entry's shared art-mode write guard (also used by the switch)."""
        return guard_for(
            self.hass.data.setdefault(DOMAIN, {}).setdefault(self._entry_id, {})
        )

    def _note_source_switch(self) -> None:
        """Record an input switch, so art-mode writes wait for CEC to settle."""
        self._art_write_guard().note_source_switch()

    @callback
    def _on_wake_nudge(self) -> None:
        """The Art Mode switch saw a half-woken TV: wake it again."""
        self.hass.async_create_task(self._async_wake_nudge())

    async def _async_wake_nudge(self) -> None:
        """Re-send the configured wake to a TV that answers but reads as off.

        #319: the magic packet brought a Frame's network up but not its panel.
        From 13:12:42 it answered REST as PowerState=standby, the Art Mode
        switch waited 20 s for "on", and the panel stayed dark until a second
        power-on five minutes later woke it in 1.4 s. The one KEY_POWER of a
        power-on goes out first, while the TV is still unreachable, so it times
        out, and nothing was sent again once the TV could hear.

        Only an idempotent wake is sent here: the configured SmartThings ON, IP
        Control powerOn or WOL. Never KEY_POWER, a toggle that turns off a set
        that is already booting, or one that woke into Art Mode while it still
        reports standby (2025 Frames do).
        """
        if self.state != MediaPlayerState.OFF:
            return
        method = PowerOnMethod(
            self._get_option(CONF_POWER_ON_METHOD, PowerOnMethod.WOL.value)
        )
        self._log.debug(
            "Power on %s: the TV answers but still reads as off; re-sending the "
            "%s wake (never KEY_POWER)",
            self._host,
            method.name,
        )
        if method == PowerOnMethod.SmartThings and self._st:
            await self._st.async_turn_on()
            return
        if method == PowerOnMethod.IPControl:
            ip_client = self._get_ip_control_client()
            if ip_client is not None:
                try:
                    await ip_client.async_power_on()
                    return
                except SamsungIPControlError as ex:
                    self._log.debug(
                        "IP Control power-on nudge for %s failed (%s); using WOL",
                        self._host,
                        ex,
                    )
        await self.hass.async_add_executor_job(self._send_wol_packet)

    @callback
    def _on_art_exited(self) -> None:
        """Art Mode was turned off from Home Assistant: apply the exit source.

        Must be a ``@callback`` like its sibling ``_on_wake_nudge``: without it
        Home Assistant runs a plain dispatcher target in an executor thread, and
        ``async_create_task`` then raises from that thread, so the exit-source
        switch never fired and every Art-Mode-off logged a RuntimeError (the
        dispatcher swallowed it). On the event loop the task is scheduled.
        """
        self.hass.async_create_task(self._async_apply_art_exit_source())

    async def _async_apply_art_exit_source(self) -> None:
        """Switch to the configured source after Art Mode was turned off.

        Only reached from Home Assistant's own Art Mode off (the switch, or
        art_set_artmode): an exit made with the remote is somebody choosing
        what to watch, and is left alone. Empty option: the TV goes back to
        its last source, which on a Frame is often TV — Samsung TV Plus.
        """
        source = str(self._get_option(CONF_ART_EXIT_SOURCE) or "").strip()
        if not source:
            return
        standby_since = time.monotonic() - ART_EXIT_SOURCE_STANDBY_GRACE
        await asyncio.sleep(ART_EXIT_SOURCE_DELAY)

        # On a Frame, turning Art Mode off IS turning the TV off, and then
        # there is no source to switch to. Measured on a QE55LS03D, 31
        # October: art off at 11:11:00.4, art_mode_changed 'off' at :00.7,
        # go_to_standby at :03.5, and this switch sent KEY_HDMI3 at :04.8 —
        # 0.3 s before both WebSocket threads terminated and the TV read
        # standby. The announcement was already in hand 1.3 s earlier.
        heard = self._art_api.standby_last_broadcast if self._art_api else None
        if heard is not None and heard >= standby_since:
            self._log.info(
                "Art Mode turned off but the TV announced it is going to "
                "standby: not switching to '%s' (art exit source option) — "
                "there is nothing to switch to on a TV that is powering off",
                source,
            )
            return

        self._log.info(
            "Art Mode turned off: switching to '%s' (art exit source option)", source
        )
        # The panel is on — Art Mode was just left — even if the media player
        # state still reads OFF from Art Mode: going through the turn-on path
        # here would send a power key to a TV that is already on.
        try:
            await self._async_select_source(source, assume_on=True)
        except HomeAssistantError as ex:
            # A background task, not a service call: nobody would see the
            # exception, so log it (a channel the option names may be invalid).
            self._log.warning(
                "Art exit source '%s' could not be applied: %s", source, ex
            )

    async def async_select_source(self, source):
        """Select input source."""
        await self._async_select_source(source)
        self._schedule_ip_state_readback()

    async def _async_select_source(self, source, *, assume_on: bool = False):
        """Select input source; ``assume_on`` skips the power-on handling."""
        self._rest_app_last_poll = None
        running_app = DEFAULT_APP
        self._delayed_set_source = None

        if (
            not assume_on
            and self.state != MediaPlayerState.ON
            and not (self._report_art_mode_as_off and self._art_mode_is_on() is True)
        ):
            if await self._async_turn_on():
                self._delayed_set_source = source
                self._delayed_set_source_time = dt_util.utcnow()
            return

        if self._source_list and source in self._source_list:
            source_key = self._source_list[source]
            await self._async_wake_for_source_switch(source, source_key)
            if not await self._async_local_source(
                source, source_key
            ) and not await self._async_send_keys(source_key):
                return
            self._note_source_switch()
        elif self._source_list and (resolved := self._resolve_source_by_id(source)):
            # Accept technical IDs (e.g. "HDMI3") in addition to display names
            source_key = resolved[1]
            source = resolved[0]  # Use display name for state
            await self._async_wake_for_source_switch(source, source_key)
            if not await self._async_local_source(
                source, source_key
            ) and not await self._async_send_keys(source_key):
                return
            self._note_source_switch()
        elif self._app_list and source in self._app_list:
            app_id = self._app_list[source]
            running_app = source
            await self._async_launch_app(app_id)
            if self._st:
                self._st.set_application(self._app_list_st[source])
        elif self._channel_list and source in self._channel_list:
            source_key = self._channel_list[source]
            await self._async_set_channel(source_key)
            return
        else:
            self._log_unsupported_source(source)
            return

        # A completed source switch invalidates the previous app reading.
        self._rest_app_name = self._rest_app_id = None
        self._rest_app_observed_at = None
        self._running_app = running_app
        self._source = source
        # Hold an input switch over the TV's report until it catches up; an
        # app is reported through the running app instead.
        self._pending_source = (
            (source, time.monotonic()) if running_app == DEFAULT_APP else None
        )

        # Reflect the new source on the card right away instead of waiting for
        # the next scheduled poll (~SCAN_INTERVAL). Recompute the media title /
        # image from the optimistic running_app and push the state; the Art
        # Mode switch (a separate entity tracking our state changes) updates
        # with it, so it no longer lingers on "Art Mode"/on for several seconds
        # after launching an app.
        await self._update_media()
        self.async_write_ha_state()

    def _log_unsupported_source(self, source: str) -> None:
        """Say what was asked for, and what would have worked.

        "Unsupported source" named neither the value nor the alternatives, and
        the value most likely to land here is a raw KEY where a source NAME
        belongs: a source list maps a name to a key, so the key goes on the
        right-hand side of that list and the name on its left is what every
        other field takes. Reported on a QE55LS03D, where the art exit source
        option held `KEY_HDMI3` and the panel simply went nowhere.
        """
        known = ", ".join(self.source_list or []) or "none"
        if source.startswith(("KEY_", "ST_", "IP_")):
            self._log.error(
                "Source '%s' is a key, not a source name. A key belongs on the "
                'right-hand side of the Source list ({"CINEMA 60": "%s"}); the '
                "name on its left is what goes here. Known sources: %s",
                source,
                source,
                known,
            )
            return
        self._log.error("Unsupported source '%s'. Known sources: %s", source, known)

    async def _async_select_source_delayed(self, source):
        """Select input source with delayed ST option."""
        if self._st:
            if self._st.state != STStatus.STATE_ON:
                # wait for smartthings available
                return

        try:
            await self.async_select_source(source)
        except HomeAssistantError as ex:
            # Runs from the update loop after a power-on, not from a service
            # call: an exception here would fail the update, so log it instead.
            self._log.warning(
                "Delayed source '%s' could not be applied: %s", source, ex
            )

    def _quick_settings_client(self):
        """The TV's local quick-settings channel client, open or not."""
        domain_data = getattr(getattr(self, "hass", None), "data", None) or {}
        data = domain_data.get(DOMAIN, {}).get(getattr(self, "_entry_id", None), {})
        return data.get(DATA_MOBILEBFF) if isinstance(data, dict) else None

    def _quick_settings(self):
        """The TV's local quick-settings channel, when it is open."""
        client = self._quick_settings_client()
        return client if client is not None and client.connected else None

    def _local_installed_apps(self) -> dict:
        """Web apps on the TV's home screen, as the remote channel lists apps.

        A Frame 2024 never answered ed.installedApp.get (no reply in three
        minutes), which left the source list without a single app. Its
        quick-settings channel listed the home-screen tiles at once, 15 of
        them, each web app with its Tizen id (d/webapp@3201907018807 is
        Netflix), the id the launch and running-app paths already use.
        Non-web tiles (s/livetv@TVPLUS) have no such id and are left out.
        """
        client = self._quick_settings_client()
        if client is None:
            return {}
        return {
            tile.app_id: App(tile.app_id, tile.title, 2)
            for tile in client.apps
            if tile.app_id
        }

    def _local_sound_mode_layer(self):
        client = self._quick_settings()
        return client.layers.get(SOUND_MODE_LAYER) if client else None

    async def _async_local_source(self, source: str, source_key: str) -> bool:
        """Switch input over the quick-settings channel; False to fall back.

        IP Control has no input switch on a Frame 2024 (inputSourceControl is
        not implemented), which left SmartThings or blind remote keys.
        launch.extsource switched TV -> HDMI3 -> TV on that TV, each answered
        "ok" and shown as the current input. The input is matched by its id
        (``ST_HDMI3``/``KEY_HDMI3`` -> ``HDMI3``) first, since the TV renames
        an HDMI input through CEC ("CINEMA 60" became "Périphérique externe
        avec CINEMA 60" once the receiver was on), then by name.
        """
        client = self._quick_settings()
        if client is None:
            return False
        match = _SOURCE_KEY_ID.match(source_key)
        short_id = match.group(1) if match else ""
        target = client.find_source(short_id, source)
        if target is None:
            # A Frame 2023 answers get.extsources with an empty list and ignores
            # KEY_HDMIx, but lists its inputs as home-screen tiles, and
            # launch.app on one switched the input at once (#413).
            return await self._async_local_source_tile(client, source, short_id)
        if not await client.async_launch_source(target.source_id):
            return False
        self._log.debug(
            "Source '%s' selected locally (%s) over the quick-settings channel",
            source,
            target.source_id,
        )
        return True

    async def _async_local_source_tile(
        self, client, source: str, short_id: str
    ) -> bool:
        """Switch input by launching its home-screen tile; False to fall back."""
        tile = client.find_source_tile(short_id, source)
        if tile is None or not await client.async_launch_app(tile.tile_id):
            return False
        self._log.debug(
            "Source '%s' selected locally through its home-screen tile (%s)",
            source,
            tile.tile_id,
        )
        return True

    async def _async_local_app(self, app_id: str) -> bool:
        """Open a home-screen app over the quick-settings channel; False to fall back.

        launch.app opened Netflix on a Frame 2024 ("ok" in 0.2 s). Only for a
        plain launch: a deep link (meta data) or an explicit method keeps the
        remote-channel path that carries it.
        """
        client = self._quick_settings()
        if client is None:
            return False
        tile = client.find_app(app_id)
        if tile is None or not await client.async_launch_app(tile.tile_id):
            return False
        self._log.debug("App %s opened locally (%s)", app_id, tile.tile_id)
        self._local_app_hold_until = time.monotonic() + LOCAL_APP_LAUNCH_HOLD
        # Still the app on screen before this launch (the caller sets the new
        # one after this returns).
        self._local_app_replaced = self._running_app
        return True

    async def _async_local_sound_mode(self, sound_mode: str) -> bool:
        """Set the sound mode over the quick-settings channel; False to fall back."""
        layer = self._local_sound_mode_layer()
        if layer is None:
            return False
        wanted = sound_mode.casefold()
        for index, element in enumerate(layer.elements):
            if wanted in (
                element.label.casefold(),
                element.element_id.rpartition("@")[2].casefold(),
            ):
                return await self._quick_settings().async_set_setting(
                    SOUND_MODE_LAYER, index
                )
        return False

    async def async_select_sound_mode(self, sound_mode):
        """Select sound mode: the TV's own quick setting first, then SmartThings."""
        if await self._async_local_sound_mode(sound_mode):
            self.async_write_ha_state()
            self._schedule_ip_state_readback()
            return
        if not self._st:
            raise HomeAssistantError(
                f"Sound mode '{sound_mode}' could not be set: the TV does not "
                "offer it right now (with a receiver on, only Standard)."
            )
        await self._st.async_set_sound_mode(sound_mode)
        self._schedule_ip_state_readback()

    async def async_select_picture_mode(self, picture_mode):
        """Select picture mode: SmartThings first, WS key when it is needed.

        The WS key exists because SmartThings can answer COMPLETED while the
        TV shows "function not available" — HDMI content protection blocks the
        cloud command on some inputs. It used to be sent on EVERY change, even
        when the cloud write had been read back as applied, so one user action
        wrote the same setting twice over two channels within a second.

        It is now sent only when SmartThings did not demonstrably apply the
        mode: no SmartThings at all, an exception, an outright failure, or a
        send that could not be verified. A verified apply sends nothing more.
        The ambiguous case still sends the key, so nothing that used to work
        stops working — this only removes the provably redundant write.
        """
        # A Frame in Art Mode locks its picture mode (it reports "Naturale" /
        # Natural and ignores any change), so writing one is futile while art
        # is on. Attempting it anyway burned the whole verify-and-fallback
        # chain for nothing: SmartThings answered COMPLETED on two argument
        # forms, each verify read back the locked mode, samsungvd.pictureMode
        # returned 422, and the user got three warnings per attempt about a TV
        # that was behaving normally (#12 — measured twice in 26 s). Say it
        # once, at info, and leave the setting alone.
        if self._art_mode_is_on() is True:
            self._log.info(
                "Not setting picture mode '%s' on %s: the TV locks its "
                "picture mode while Art Mode is on. Leave Art Mode first.",
                picture_mode,
                self._host,
            )
            return

        self._picture_mode_seq += 1
        seq = self._picture_mode_seq

        mode_id = ""
        if self._st:
            mode_id = self._st.picture_mode_map.get(picture_mode, "")

        # Local first: pictureModeControl sets the mode in one round trip and
        # echoes the applied value, with no cloud lag to verify against. A
        # refusal — a model without the method, or a mode the current input
        # does not offer — falls through to the SmartThings/WS chain unchanged.
        if await self._async_ip_control_picture_mode(picture_mode, mode_id):
            return

        applied = False
        if self._st:
            try:
                applied = await self._st.async_set_picture_mode(picture_mode) is True
            except Exception:
                applied = False

        if applied:
            self._log.debug(
                "Picture mode '%s' verified applied via SmartThings; "
                "not sending the WS key as well",
                picture_mode,
            )
            return

        if seq != self._picture_mode_seq:
            # A newer selection arrived while SmartThings was verifying this
            # one; its own call decides about the key.
            self._log.debug(
                "Picture mode '%s' superseded by a newer request; not sending "
                "the WS key",
                picture_mode,
            )
            return

        # SmartThings could not be confirmed to have applied it — send the key,
        # which also covers the HDMI-restricted case above.
        ws_key = picture_mode_ws_key(picture_mode, mode_id)
        if ws_key:
            await self.async_send_command(ws_key)
            self._log.debug(
                "Picture mode '%s' sent via WS key %s (SmartThings did not "
                "confirm it applied)",
                picture_mode,
                ws_key,
            )
        else:
            self._log.debug(
                "No WS key for picture mode '%s' (id=%s) — skipping WS fallback",
                picture_mode,
                mode_id or "unknown",
            )

    async def _async_launch_hue_sync_app(self) -> None:
        """Launch the Hue Sync TV app and wait for its session to come up.

        samsungvd.lightControl only steers an already-running session (#266), so
        this is what makes start_hue_sync work when the app is not running.
        """
        try:
            await self._rest_api.async_rest_app_run(HUE_SYNC_APP_ID)
        except Exception as err:  # noqa: BLE001 - surfaced as a clear HA error
            raise HomeAssistantError(
                "Could not launch the Philips Hue Sync app on the TV "
                f"({HUE_SYNC_APP_ID}): {err}. Make sure it is installed."
            ) from err
        # Give the TV a few seconds to establish the session before setting the
        # mode; poll the capability rather than sleeping a fixed long time.
        for _ in range(8):
            await asyncio.sleep(1.5)
            if await self._st.async_hue_sync_session_active():
                return
        raise HomeAssistantError(
            "Launched the Philips Hue Sync app but no sync session came up in "
            "time. Open the app on the TV once and confirm it is paired with your "
            "Hue bridge, then try again."
        )

    async def _async_set_hue_sync(self, enabled: bool) -> None:
        """Start or stop Hue Sync, turning a missing capability into a clear error."""
        if not self._st:
            raise HomeAssistantError("SmartThings is not configured for this TV")

        # samsungvd.lightControl only controls a running Hue Sync session; with no
        # session, setLightControlMode returns COMPLETED and does nothing (#266).
        # active: True = running, False = no session, None = couldn't read it.
        active = await self._st.async_hue_sync_session_active()
        if enabled:
            if active is False:
                # Restore start-from-HA that Samsung broke ~2026-09 by launching
                # the app first (it no longer persists the session on its own).
                await self._async_launch_hue_sync_app()
        elif active is False:
            # Nothing to stop — say so instead of a green check that did nothing.
            raise HomeAssistantError(
                "Hue Sync is not currently running on this TV, so there is "
                "nothing to stop."
            )

        try:
            await self._st.async_set_hue_sync(enabled)
        except ClientResponseError as err:
            raise await self._hue_sync_refused(enabled, err) from err
        except SmartThingsCapabilityUnsupported as err:
            raise HomeAssistantError(
                f"This TV does not currently expose the {err} SmartThings "
                "capability, so Hue Sync cannot be controlled. Check that the "
                "Philips Hue Sync TV app is installed on the TV and paired with "
                "your Hue bridge — on some models the capability only appears "
                "once it is set up. If it is already set up, the model does not "
                "support this."
            ) from err

    async def _hue_sync_refused(
        self, enabled: bool, err: ClientResponseError
    ) -> HomeAssistantError:
        """A readable error for a Hue Sync command SmartThings refused.

        Anything but the 422 handled in async_set_hue_sync used to escape as a
        raw ClientResponseError, which Home Assistant shows as "Unknown error"
        (#298). The message keeps SmartThings' own reason. On a 409 Conflict the
        TV did not accept the command in its current state; whether SmartThings
        can reach the TV at all is the first thing to tell apart, so its health
        is read and logged.
        """
        action = "start" if enabled else "stop"
        message = (
            f"SmartThings refused to {action} Hue Sync on this TV "
            f"(HTTP {err.status}: {err.message})."
        )
        if err.status == 409:
            health = await self._st.async_device_health()
            self._log.warning(
                "Hue Sync %s refused with 409 Conflict (%s); TV health in "
                "SmartThings: %s",
                action,
                err.message,
                health,
            )
            if health == "OFFLINE":
                message += (
                    " SmartThings reports the TV as OFFLINE, so the command never "
                    "reached it. Check that the TV is on and connected to the "
                    "internet, then try again."
                )
            elif health == "UNKNOWN":
                # async_device_health's own value when the read itself failed.
                message += (
                    " The TV's SmartThings health could not be read (see the log), "
                    "so whether SmartThings can reach it is not known."
                )
            else:
                message += (
                    " SmartThings refused the command in the TV's current state "
                    f"(TV health: {health}). Check whether Hue Sync can be "
                    "controlled from the SmartThings app right now, and whether "
                    "restarting the Hue Sync app on the TV clears it."
                )
        return HomeAssistantError(message)

    async def async_start_hue_sync(self) -> None:
        """Start Philips Hue Sync, launching the TV app if no session runs."""
        await self._async_set_hue_sync(True)

    async def async_stop_hue_sync(self) -> None:
        """Stop Philips Hue Sync."""
        await self._async_set_hue_sync(False)

    # ==========================================
    # Frame Art Extended Service Methods
    # ==========================================

    def _store_art_result(self, result: dict) -> None:
        """Store art service result and trigger state update.

        Important: Remove thumbnail_base64 from stored result to prevent
        entity attributes from becoming too large.
        """
        # Create a copy without the base64 data
        stored_result = result.copy()
        if "thumbnail_base64" in stored_result:
            # Replace with size info instead of full base64
            base64_size = len(stored_result["thumbnail_base64"])
            stored_result.pop("thumbnail_base64")
            stored_result["thumbnail_base64_size"] = base64_size
            stored_result["thumbnail_note"] = "Base64 data removed to save space"

        self._frame_art_last_result = stored_result
        self.async_write_ha_state()

    async def _ensure_frame_tv_check(self) -> bool:
        """Check if Frame TV is supported (cached on success only).

        A failed check (exception or False) is NOT cached so that transient
        startup failures (TV not yet reachable) are retried on the next call,
        avoiding a permanent "Frame TV not supported" state until reload.

        NOTE: this intentionally does NOT read or persist CONF_IS_FRAME_TV.
        Having media_player also write that flag at runtime (via
        async_update_entry, on top of the sensor platform already doing so)
        regressed the power/Art Mode state sync — the switch could report off
        while the TV was on. The flag is cheap to re-derive: a single ~5s REST
        probe per startup, cached in memory for the rest of the session.
        """
        if self._frame_tv_supported:
            return True
        try:
            result = await self._art_api.supported()
            if result:
                self._frame_tv_supported = True
            return bool(result)
        except Exception as ex:
            self._log.debug("Frame TV support check failed: %s", ex)
            return False

    async def async_art_get_artmode(self) -> dict:
        """Get the current Art Mode status."""
        if not await self._ensure_frame_tv_check():
            result = {"error": "Frame TV not supported"}
            self._store_art_result(result)
            return result
        try:
            status = await self._art_api.get_artmode()
            result = {"service": "art_get_artmode", "status": status}
            if status is None:
                # A bare null left the user guessing (#442): say it is the TV
                # that stayed silent, not an Art Mode state.
                result["error"] = "The TV did not answer the Art Mode request"
            self._store_art_result(result)
            return result
        except Exception as ex:
            result = {"service": "art_get_artmode", "error": str(ex)}
            self._store_art_result(result)
            return result

    async def async_art_set_artmode(self, enabled: bool) -> dict:
        """Enable or disable Art Mode."""
        if not await self._ensure_frame_tv_check():
            result = {"error": "Frame TV not supported"}
            self._store_art_result(result)
            return result
        await settle_after_source_switch(
            self._art_write_guard(), self._log, "art_set_artmode"
        )
        try:
            applied = await self._art_api.set_artmode(enabled)
            # Only a confirmed change is a success. set_artmode returns False
            # when neither the TV's answer nor an art_mode_changed broadcast
            # came back; reporting success then hid a dead art channel (#442).
            result = {
                "service": "art_set_artmode",
                "success": bool(applied),
                "enabled": enabled,
            }
            if not applied:
                result["error"] = (
                    "The TV did not confirm the Art Mode change"
                    if self._art_api.last_set_artmode_sent
                    else "The request never reached the TV: the Art Mode "
                    "channel is not open"
                )
            self._store_art_result(result)
            if applied and not enabled:
                self.hass.async_create_task(self._async_apply_art_exit_source())
            return result
        except Exception as ex:
            result = {"service": "art_set_artmode", "error": str(ex)}
            self._store_art_result(result)
            return result

    async def async_art_available(self, category_id: str | None = None) -> dict:
        """Get list of available artwork on the TV."""
        if not await self._ensure_frame_tv_check():
            result = {"error": "Frame TV not supported"}
            self._store_art_result(result)
            return result
        try:
            artwork_list = await self._art_api.available(category_id)
            result = {
                "service": "art_available",
                "count": len(artwork_list),
                "artwork": artwork_list,
            }
            self._store_art_result(result)
            return result
        except Exception as ex:
            result = {"service": "art_available", "error": str(ex)}
            self._store_art_result(result)
            return result

    async def async_art_get_current(self) -> dict:
        """Get information about the currently displayed artwork."""
        if not await self._ensure_frame_tv_check():
            result = {"error": "Frame TV not supported"}
            self._store_art_result(result)
            return result
        try:
            current = await self._art_api.get_current()
            result = {"service": "art_get_current", "current": current}
            self._store_art_result(result)
            return result
        except Exception as ex:
            result = {"service": "art_get_current", "error": str(ex)}
            self._store_art_result(result)
            return result

    async def async_art_identify(self, force: bool = False) -> dict:
        """Identify the currently displayed artwork (reverse search + LLM).

        Opt-in pipeline (v8.4). Resolves the current content_id, then delegates
        to the shared entry point (config resolve + cache-first identification
        on the byte-stable current.jpg). Returns the result dict, usable via a
        service ``response_variable``. The automatic per-artwork trigger lives
        on the Art Metadata sensor.
        """
        from .art_identify import async_identify_for_entry, get_shared_cache

        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        if entry is None:
            return {"error": "config entry not found"}
        try:
            current = await self._art_api.get_current()
        except Exception as ex:  # noqa: BLE001 — surfaced to the caller
            return {"error": f"could not read current artwork: {ex}"}
        content_id = (current or {}).get("content_id")

        cache = get_shared_cache(self.hass, self._entry_id)
        return await async_identify_for_entry(
            self.hass, entry, content_id, cache=cache, force=force
        )

    def _art_panel_size(self) -> tuple[int, int]:
        """Panel resolution for upload fitting, as the TV reports it."""
        from .api._image_prep import panel_size  # noqa: PLC0415 - lazy

        resolution = None
        if (info := self._device_info) and (device := info.get("device")):
            resolution = device.get("resolution")
        return panel_size(resolution)

    async def _async_art_rotation(self) -> str | None:
        """How the panel hangs ("landscape" / "portrait"), or None if unread.

        Uploads are fitted to it: a landscape-hung Frame never displays a
        photo taller than its 2160 px panel (see _image_prep.fit_box). A short
        timeout: an unanswered read must not hold an upload, and None falls
        back to the landscape box, which every Frame displays.
        """
        try:
            async with asyncio.timeout(5):
                return await self._art_api.get_current_rotation()
        except Exception as ex:  # noqa: BLE001 - never block an upload on this
            self._log.debug("Frame Art: could not read the panel rotation: %s", ex)
            return None

    async def _panel_shows_art(self) -> bool | None:
        """getTVStates.pictureMode == "Ambient", or None when it cannot be read.

        Needs only IP Control to be paired: this is a plain state getter, not
        the artModeControl flag the art-mode option guards.
        """
        client = self._get_ip_control_client()
        if client is None:
            return None
        try:
            return await client.async_panel_shows_art()
        except SamsungIPControlError:
            return None

    async def _ensure_tv_awake_for_art(self) -> bool:
        """Ensure the TV is powered, WITHOUT forcing it into Art Mode.

        Uploading artwork only needs the art app reachable, not the panel
        showing art — the SmartThings app uploads happily while the TV is on
        a normal input. Yanking the picture away from whatever the user is
        watching just to store a file is the wrong trade-off, so operations
        that merely write to the art library use this instead of
        ``_ensure_art_mode_ready``.

        A Frame in Art Mode reports media_player state OFF, so art_mode_status
        is checked first: that is "powered and art app alive". Otherwise any
        non-OFF state means the TV is on in normal viewing and the art channel
        answers there too. Only a genuinely powered-off TV is woken up — and
        even then Art Mode is not forced; the TV returns to whatever state it
        was left in.
        """
        if self.extra_state_attributes.get(ATTR_ART_MODE_STATUS) == STATE_ON:
            self._log.debug("Frame Art: TV in Art Mode, ready")
            return True

        if self.state != MediaPlayerState.OFF:
            self._log.debug("Frame Art: TV on (normal viewing), ready")
            return True

        # state OFF is ambiguous on a Frame — Art Mode reports OFF too, and the
        # art_mode_status attribute can be stale or unknown. Confirm with the
        # TV itself before waking anything: powering on a panel that is already
        # running toggles it out of Art Mode onto the last input (HDMI).
        if self._art_api is not None:
            try:
                if await self._art_api.on():
                    self._log.debug("Frame Art: TV reports powered, ready")
                    return True
            except Exception:  # noqa: BLE001 - best effort probe
                pass

        # Off, or gone. Tell the two apart before spending 10s trying to wake
        # something that will never answer: a Frame in standby still serves its
        # REST endpoint, an unplugged or faulty one does not. Without this an
        # upload to a dead TV simply hung with nothing in the UI to explain it.
        if await self._async_load_device_info(force=True) is None:
            self._log.warning(
                "Frame Art: %s is unreachable — cannot upload. Check the TV is "
                "powered at the mains and on the network.",
                self._host,
            )
            return False

        # Genuinely off: power it on, then leave the mode alone.
        ip_client = self._get_ip_control_client()
        if ip_client is not None:
            try:
                if await ip_client.async_get_power_state() != "powerOff":
                    self._log.debug("Frame Art: IP Control reports powered, ready")
                    return True
                await ip_client.async_power_on()
                await asyncio.sleep(3)
                self._log.debug("Frame Art: TV powered on via IP Control")
                return True
            except SamsungIPControlError as ex:
                self._log.debug(
                    "Frame Art: IP Control power-on failed (%s); "
                    "falling back to Art Mode activation",
                    ex,
                )

        # No IP Control (or it failed): the WebSocket path can only wake a
        # Frame into Art Mode, so fall back to the full helper.
        return await self._ensure_art_mode_ready()

    async def _ensure_art_mode_ready(self) -> bool:
        """Ensure TV is on and in Art Mode. Turn it on and activate Art Mode if needed.

        Uses SmartThings as fallback if WebSocket connection fails.

        Returns:
            bool: True if TV is ready in Art Mode, False if failed
        """
        # Fast path: if the TV is already in Art Mode, there is nothing to do.
        # A Frame in Art Mode reports media_player state OFF, so we must NOT
        # treat state==OFF as "powered off" without checking art mode first —
        # otherwise async_turn_on() would send KEY_POWER and toggle the panel
        # OUT of Art Mode. The art_mode_status attribute (IP Control cache or
        # WebSocket art channel) is the authoritative signal here.
        if self.extra_state_attributes.get(ATTR_ART_MODE_STATUS) == STATE_ON:
            self._log.debug("Frame Art: already in Art Mode, ready")
            return True

        guard = self._art_write_guard()

        # An input switch we just sent is still being negotiated over HDMI-CEC;
        # writing art mode into that window is the collision that wedges some
        # Frames. Wait it out rather than refuse: the request is still wanted.
        await settle_after_source_switch(guard, self._log, "Frame Art")

        # Panel truth before anything is written or toggled. art_mode_status
        # is a derived reading (IP flag, WebSocket art channel, SmartThings)
        # and every one of those sources can be stale or wedged; the panel's
        # own pictureMode cannot. If it shows Ambient, the TV IS in Art Mode
        # and the only wrong move is to act on the stale reading — which used
        # to mean an artModeOn at a panel already showing art on every
        # automation run, or a KEY_POWER that toggled it out of art and back.
        panel = await self._panel_shows_art()
        if panel:
            self._log.warning(
                "Frame Art: art_mode_status reads off but the panel shows Ambient "
                "— the reading is stale; treating the TV as in Art Mode and NOT "
                "writing"
            )
            guard.record_verified(True)
            return True

        try:
            guard.check(True)
        except ArtModeWriteSuppressed as ex:
            self._log.warning("Frame Art: %s", ex)
            return False

        # Prefer the reliable IP Control path to enter Art Mode when paired:
        # the explicit artModeOn command moves the panel even on TVs whose
        # WebSocket art channel is unresponsive ("zombie") or whose
        # set_artmode times out. Power on first (returns into the last state)
        # then force Art Mode on.
        #
        # Gated on CONF_IP_CONTROL_ART_MODE like every other art-mode write
        # over IP Control: with that option off, no artModeOn/artModeOff is
        # sent (the getter is still read, see _refresh_ip_art_mode). See the
        # switch's _set_artmode for why the write path used to escape the
        # setting, and why that was wrong.
        ip_client = (
            self._get_ip_control_client()
            if self._get_option(CONF_IP_CONTROL_ART_MODE, False)
            else None
        )
        if ip_client is not None:
            try:
                if self.state == MediaPlayerState.OFF:
                    if await ip_client.async_get_power_state() == "powerOff":
                        await ip_client.async_power_on()
                        await asyncio.sleep(3)
                await ip_client.async_set_art_mode_on()
            except SamsungIPControlError as ex:
                self._log.debug(
                    "Frame Art: IP Control art-mode activation failed (%s); "
                    "falling back to WebSocket",
                    ex,
                )
            else:
                # Read the panel back rather than trusting the accepted command.
                await asyncio.sleep(2)
                after = await self._panel_shows_art()
                if after:
                    guard.record_verified(True)
                    self._log.debug("Frame Art: Art Mode activated via IP Control")
                    return True
                guard.record_unverified(True)
                if after is None:
                    self._log.debug(
                        "Frame Art: artModeOn accepted but the panel could not be "
                        "read back"
                    )
                    return True
                self._log.warning(
                    "Frame Art: artModeOn was accepted but the panel did not "
                    "switch to Ambient — not retrying within the cooldown"
                )
                return False

        # Check if TV is off, turn it on if needed
        woken = False
        if self.state == MediaPlayerState.OFF:
            self._log.info("Frame Art: TV is off, turning it on first...")

            try:
                # Never send the power key at a Frame whose art channel says
                # art is on: on a Frame that key TOGGLES the panel out of Art
                # Mode onto the last input. The panel read above already
                # returned for a confirmed Ambient; this covers the case where
                # the panel could not be read.
                if self._ws.artmode_status == ArtModeStatus.On:
                    self._log.debug(
                        "Frame Art: art channel reports art on; not sending "
                        "the power key"
                    )
                    raise _SkipPowerOn
                # Try normal WebSocket turn on first
                await self.async_turn_on()
                woken = True

                # Wait for TV to power up and be ready
                self._log.debug("Frame Art: Waiting for TV to be ready...")
                await asyncio.sleep(10)  # Wait for full TV startup

            except _SkipPowerOn:
                pass
            except Exception as ex:
                # WebSocket failed, try SmartThings fallback
                if (
                    "1005" in str(ex)
                    or "saturated" in str(ex).lower()
                    or "closed" in str(ex).lower()
                ):
                    self._log.warning(
                        "Frame Art: WebSocket connection failed (TV may be in sleep mode), "
                        "trying SmartThings fallback..."
                    )

                    # Try SmartThings if available
                    if self._st:
                        try:
                            await self._st.async_turn_on()
                            woken = True
                            self._log.info("Frame Art: TV turned on via SmartThings")

                            # Wait longer for TV to wake from sleep mode
                            self._log.debug("Frame Art: Waiting for TV to wake up...")
                            await asyncio.sleep(15)

                        except Exception as st_ex:
                            self._log.error(
                                "Frame Art: SmartThings fallback also failed: %s", st_ex
                            )
                            return False
                    else:
                        self._log.error(
                            "Frame Art: SmartThings not configured, cannot use fallback"
                        )
                        return False
                else:
                    self._log.error("Frame Art: Failed to turn on TV: %s", ex)
                    return False

        # A power-on attempt is no proof the TV came up: async_turn_on returns
        # nothing, and a KEY_POWER that fails falls back to the wake method
        # without raising. 8.10.0 log, a Frame leaving the network as it went
        # into standby: KEY_POWER failed (OSError), and 10 s later "TV should
        # now be on" was logged, then "Art Mode is OFF" (nothing had answered)
        # and "Failed to activate Art Mode". Its REST endpoint, which a Frame
        # in standby still serves, did not answer either. One more try after
        # 5 s for a TV slow to come back on the network.
        if woken:
            answered = await self._async_load_device_info(force=True) is not None
            if not answered:
                await asyncio.sleep(5)
                answered = await self._async_load_device_info(force=True) is not None
            if not answered:
                self._log.warning(
                    "Frame Art: %s did not answer after the power-on attempt; "
                    "cannot activate Art Mode. Check the TV is powered at the "
                    "mains and on the network.",
                    self._host,
                )
                return False
            self._log.info("Frame Art: TV answers after the power-on")

        # TV is now on (or was already on), check if Art Mode is active
        self._log.debug("Frame Art: TV is on, checking if Art Mode is active...")

        writing = False
        try:
            # Check current Art Mode status
            async with asyncio.timeout(8):
                art_mode_status = await self._art_api.get_artmode()

            if art_mode_status == "on":
                self._log.debug("Frame Art: Art Mode already active")
                guard.record_verified(True)
                return True

            # Art Mode is not active, activate it. None is no answer at all
            # (the art channel did not open), not an "off".
            if art_mode_status is None:
                self._log.info(
                    "Frame Art: Art Mode state unknown (the art channel did not "
                    "answer), activating it..."
                )
            else:
                self._log.info("Frame Art: Art Mode is OFF, activating it...")
            writing = True
            result = await self._write_art_mode_on(woken)
            writing = False

            if not result:
                self._log.error(
                    "Frame Art: Failed to activate Art Mode — the TV answered "
                    "neither the write nor with a broadcast"
                )
                self._hold_art_on_if_sent(guard)
                return False

            # Wait a bit, then read back rather than trust the return value —
            # set_artmode can report success without moving the panel.
            await asyncio.sleep(2)
            try:
                async with asyncio.timeout(8):
                    confirmed = await self._art_api.get_artmode()
            except Exception:  # noqa: BLE001 - read-back is best effort
                confirmed = None
            if confirmed == "on":
                guard.record_verified(True)
                self._log.info("Frame Art: Art Mode successfully activated")
                return True
            guard.record_unverified(True)
            if confirmed is None:
                self._log.info("Frame Art: Art Mode activated (not read back)")
                return True
            self._log.warning(
                "Frame Art: set_artmode reported success but the TV still reports "
                "art mode %s — not retrying within the cooldown",
                confirmed,
            )
            return False

        except asyncio.TimeoutError:
            self._log.error("Frame Art: Timeout checking/activating Art Mode")
            # Cut short by the 10 s timeout after its request went out: held
            # like a failed write. Not on get_artmode's timeout, where the
            # flag is left over from an earlier write.
            if writing:
                self._hold_art_on_if_sent(guard)
            return False
        except Exception as ex:
            self._log.error("Frame Art: Error ensuring Art Mode: %s", ex)
            return False

    async def _write_art_mode_on(self, after_power_on: bool) -> bool:
        """Write art mode on, retrying, and accept a late broadcast as proof.

        ``set_artmode`` already races the TV's reply against its
        ``art_mode_changed`` broadcast, but on a Frame that has just woken
        both land after the 5 s request budget, so it returns false for a
        write the TV goes on to honour. Two things are needed and neither was
        here: a few more seconds of listening before an attempt is called
        lost, and another attempt when it really was dropped — see
        ART_ON_BROADCAST_GRACE for the measurements.

        The broadcast mark is taken once, before the first attempt, so a
        broadcast answering an earlier write still counts when it arrives
        during a later one. That is what the Art Mode switch does, and why
        the switch recovered the TV this path had given up on.
        """
        attempts = ART_ON_ATTEMPTS_AFTER_POWER_ON if after_power_on else ART_ON_ATTEMPTS
        since = self._art_api.art_mode_broadcast_count

        for attempt in range(attempts):
            try:
                async with asyncio.timeout(10):
                    if await self._art_api.set_artmode(True):
                        return True
            except asyncio.TimeoutError:
                # One slow attempt is not the end of the operation; the
                # broadcast may still arrive, and another write may land.
                self._log.debug(
                    "Frame Art: art-mode write %d/%d timed out", attempt + 1, attempts
                )

            last = attempt == attempts - 1
            if not last:
                self._log.debug(
                    "Frame Art: art-mode write %d/%d went unanswered; retrying "
                    "in %.0fs",
                    attempt + 1,
                    attempts,
                    ART_ON_RETRY_DELAY,
                )
            # The wait between attempts is itself a listening window, so only
            # the last attempt pays the full grace. A broadcast slower than
            # the retry delay therefore costs one redundant write before it
            # is seen — which is the right side to err on: "dropped" and
            # "slow" are indistinguishable until one of them answers, the
            # dropped write is the case that actually stranded the TV, and a
            # second artModeOn at a panel already turning to art is a no-op.
            if await self._art_mode_confirmed_by_broadcast(
                since,
                attempt,
                attempts,
                ART_ON_BROADCAST_GRACE if last else ART_ON_RETRY_DELAY,
            ):
                return True

        return False

    async def _art_mode_confirmed_by_broadcast(
        self, since: int, attempt: int, attempts: int, seconds: float
    ) -> bool:
        """Watch for the TV's own art-on broadcast for up to ``seconds``."""
        deadline = time.monotonic() + seconds
        while True:
            if self._art_api.art_mode_broadcast_since(since, True):
                self._log.info(
                    "Frame Art: the TV broadcast Art Mode ON after write %d/%d "
                    "had already timed out — treating it as applied",
                    attempt + 1,
                    attempts,
                )
                return True
            if time.monotonic() >= deadline:
                return False
            await asyncio.sleep(0.5)

    def _hold_art_on_if_sent(self, guard) -> None:
        """Hold a failed art-on against a retry if its request left HA.

        Not when set_artmode never handed its request to the socket (the
        channel could not be opened: failed, rate-limited, backing off, or the
        send itself failed): recording that would refuse the next art-on for
        ART_MODE_WRITE_COOLDOWN although nothing reached the TV. A write that
        was sent is held even if the channel dropped before the TV answered.
        """
        if self._art_api.last_set_artmode_sent:
            guard.record_unverified(True)

    async def async_art_select_image(
        self,
        content_id: str,
        category_id: str | None = None,
        show: bool = True,
        wake: bool = True,
    ) -> dict:
        """Select and display a piece of artwork.

        By default the TV is powered on and switched to Art Mode first. With
        ``wake`` false the artwork is only changed while Art Mode is already
        on screen: a slideshow loop running all night otherwise powered a
        sleeping Frame back on at every interval.
        """
        if not await self._ensure_frame_tv_check():
            self._log.warning("Frame TV art mode is not supported on this device")
            return {"error": "Frame TV not supported"}

        if not wake and self._art_mode_is_on() is not True:
            self._log.debug(
                "Frame Art: not selecting %s — Art Mode is not on and wake is off",
                content_id,
            )
            return {"skipped": True, "content_id": content_id, "reason": "art_mode_off"}

        # Ensure TV is on and in Art Mode
        if not await self._ensure_art_mode_ready():
            return {"error": "Failed to turn on TV"}

        # Select the artwork
        try:
            if not await self._art_api.select_image(content_id, category_id, show):
                # False when the TV never answered: a silent channel, or an
                # artwork it stored but cannot display — a portrait upload
                # taller than a landscape panel got no answer at all (#389).
                # Don't claim success (#401). A refusal is an answer, so name it.
                # Silence is not proof it was dropped: a Frame whose art app was
                # stuck showed the artwork 48 s after the request (#572).
                refusal = self._art_api.last_select_error
                return {
                    "error": (
                        f"the TV refused: {refusal}"
                        if refusal
                        else "no answer from the TV; it may still apply it later"
                    ),
                    "content_id": content_id,
                }
            return {"success": True, "content_id": content_id}
        except Exception as ex:
            self._log.error("Error selecting artwork: %s", ex)
            return {"error": str(ex)}

    async def _validate_matte_id(self, matte_id: str | None) -> str | None:
        """Return an error message when the TV cannot render this matte id.

        A matte is "<type>_<color>" and BOTH halves must come from the TV's own
        lists, which differ by model — sending an id built from a type and a
        colour this panel does not know makes the TV reject the upload with its
        own error, or (worse, seen on a QN55LS03HEFXZA) store the artwork and
        then fail rendering it, which looks like a TV fault rather than a bad
        parameter (#243).

        Returns None when the id is usable, or when the TV's lists could not be
        read — an unreachable list must never block an upload that would have
        worked.
        """
        # The TV itself reports some ids upper-cased (get_current_artwork and
        # the slideshow list return "NONE" or "SHADOWBOX_POLAR" next to
        # "shadowbox_black"), so an id copied from those attributes must not be
        # refused: compare case-insensitively against the lower-cased lists.
        if not matte_id or matte_id.lower() == "none":
            return None

        try:
            matte = await self._art_api.get_matte_list(include_color=True)
        except Exception as ex:  # noqa: BLE001 - never block an upload on this
            self._log.debug("Frame Art: could not read the matte list: %s", ex)
            return None
        if matte is None:
            # The TV did not answer — never block an upload that would work.
            self._log.debug("Frame Art: the TV did not answer get_matte_list")
            return None
        matte_types, matte_colors = matte
        types_list, colors_list = parse_matte_options(matte_types, matte_colors)
        types = set(types_list)
        colors = set(colors_list)
        if not types or not colors:
            return None

        matte_type, _, matte_color = matte_id.lower().partition("_")
        unknown = []
        if matte_type not in types:
            unknown.append(f"type '{matte_type}' (this TV has: {sorted(types)})")
        if matte_color not in colors:
            unknown.append(f"colour '{matte_color}' (this TV has: {sorted(colors)})")
        if unknown:
            return f"matte_id '{matte_id}' is not valid on this TV: " + "; ".join(
                unknown
            )
        return None

    async def async_art_upload(
        self,
        file_path: str,
        matte_id: str = "shadowbox_polar",
        file_type: str = "jpg",
        show: bool = False,
    ) -> dict:
        """Upload an image to the TV as artwork."""
        self._log.info("Frame Art: Starting upload of %s", file_path)

        if not await self._ensure_frame_tv_check():
            self._log.warning("Frame TV art mode is not supported on this device")
            return {"error": "Frame TV not supported"}

        # Only needs the art app reachable — do not force Art Mode on.
        if not await self._ensure_tv_awake_for_art():
            return {"error": "TV unreachable or could not be turned on"}

        try:
            # Check if file exists
            file_exists = await self.hass.async_add_executor_job(
                lambda: __import__("os").path.exists(file_path)
            )
            if not file_exists:
                self._log.error("Frame Art: File not found: %s", file_path)
                return {"error": f"File not found: {file_path}"}

            # Get file size for logging
            file_size = await self.hass.async_add_executor_job(
                lambda: __import__("os").path.getsize(file_path)
            )
            self._log.info(
                "Frame Art: Uploading file %s (%d bytes) with matte=%s",
                file_path,
                file_size,
                matte_id,
            )

            if matte_error := await self._validate_matte_id(matte_id):
                self._log.error("Frame Art: %s", matte_error)
                return {"error": matte_error}

            content_id = await self._art_api.upload(
                file_path,
                matte=matte_id,
                file_type=file_type,
                hass=self.hass,
                panel=self._art_panel_size(),
                rotation=await self._async_art_rotation(),
            )
            if content_id:
                self._log.info(
                    "Frame Art: Upload successful, content_id=%s", content_id
                )

                # The TV often needs a while (sometimes minutes) to generate the
                # thumbnail for a just-uploaded image, so the immediate batch
                # fetch fails for it ("No data"/"Connection reset") and the
                # gallery shows a missing thumbnail until a later refresh happens
                # to pick it up. Retry this specific content_id with backoff in
                # the background until its thumbnail is available.
                self.hass.async_create_task(self._retry_new_thumbnail(content_id))

                if show:
                    await self.async_art_select_image(content_id, show=True)

                return {"success": True, "content_id": content_id}

            self._log.error("Frame Art: Upload failed - no content_id returned")
            return {"error": "Upload failed - no content_id returned"}
        except Exception as ex:
            self._log.error("Error uploading artwork: %s", ex)
            import traceback

            self._log.debug("Frame Art: Upload traceback: %s", traceback.format_exc())
            return {"error": str(ex)}

    @callback
    def _apply_art_folder_sync(self) -> None:
        """Start, restart or stop folder sync to match the options."""
        from .art_folder_sync import ArtFolderSync  # noqa: PLC0415 - lazy

        wanted = None
        folder = (self._get_option(CONF_ART_FOLDER_PATH) or "").strip()
        if self.hass is not None and self._get_option(CONF_ART_FOLDER_SYNC, False):
            if folder:
                wanted = ArtFolderSync(
                    self.hass,
                    self,
                    self._entry_id,
                    folder=folder,
                    matte=self._get_option(
                        CONF_ART_FOLDER_MATTE, DEFAULT_ART_FOLDER_MATTE
                    ),
                    portrait_fill=self._get_option(
                        CONF_ART_FOLDER_PORTRAIT_FILL, DEFAULT_ART_FOLDER_PORTRAIT_FILL
                    ),
                    delete_mode=self._get_option(
                        CONF_ART_FOLDER_DELETE, DEFAULT_ART_FOLDER_DELETE
                    ),
                    slideshow=self._get_option(
                        CONF_ART_FOLDER_SLIDESHOW, DEFAULT_ART_FOLDER_SLIDESHOW
                    ),
                    shuffle=self._get_option(CONF_ART_FOLDER_SHUFFLE, True),
                    interval=self._get_option(
                        CONF_ART_FOLDER_INTERVAL, DEFAULT_ART_FOLDER_INTERVAL
                    ),
                )
        current = self._art_folder_sync
        if current is not None and wanted is not None:
            if current.settings == wanted.settings:
                return
        if current is not None:
            current.async_stop()
            self._art_folder_sync = None
        if wanted is not None:
            self._art_folder_sync = wanted
            wanted.async_start()

    async def async_art_folder_sync(self, redate_existing: bool = False) -> dict:
        """Run a folder sync pass now (the service); needs folder sync enabled.

        ``redate_existing``: also re-send art synced before photo dates were
        sent, so the TV shows when each photo was taken (new content ids).
        """
        if self._art_folder_sync is None:
            return {"error": "Folder sync is not enabled in the options"}
        if not await self._ensure_frame_tv_check():
            return {"error": "Frame TV not supported"}
        if not await self._ensure_tv_awake_for_art():
            return {"error": "TV unreachable or could not be turned on"}
        return await self._art_folder_sync.async_sync(redate=redate_existing)

    async def async_art_upload_batch(
        self,
        folder: str,
        matte_id: str = "shadowbox_polar",
        throttle: float = 2.0,
        skip_unchanged: bool = True,
        dedup: bool = False,
    ) -> dict:
        """Upload every image in a folder, cheaply and idempotently.

        Re-running the same folder uploads only new/changed files (a per-folder
        sidecar tracks what was uploaded), and uploads are throttled so large
        batches complete instead of failing partway through. With ``dedup``,
        also skip a candidate that perceptually matches art already on the TV
        (compared against the downloaded thumbnails), robust to the TV's
        re-encode, with a strict anti-false-skip threshold.
        """
        import os

        self._log.info("Frame Art: batch upload from %s (dedup=%s)", folder, dedup)

        if not await self._ensure_frame_tv_check():
            return {"error": "Frame TV not supported"}
        # Writing to the art library does not require the panel to show art.
        if not await self._ensure_tv_awake_for_art():
            return {"error": "TV unreachable or could not be turned on"}

        from .api._upload_sidecar import list_images

        is_dir = await self.hass.async_add_executor_job(os.path.isdir, folder)
        if not is_dir:
            return {"error": f"Folder not found: {folder}"}
        files = await self.hass.async_add_executor_job(list_images, folder)
        if not files:
            return {"uploaded": [], "skipped": 0, "failed": [], "note": "no images"}

        # Per-folder sidecar (hidden; excluded from the *.jpg gallery filter).
        sidecar_path = (
            os.path.join(folder, ".samsungtv_upload.json") if skip_unchanged else None
        )
        # Reference = the personal thumbnails already downloaded from the TV.
        dedup_dir = None
        if dedup:
            dedup_dir = art_dir(self.hass, self._entry_id, "personal")

        result = await self._art_api.upload_batch(
            files,
            matte=matte_id,
            hass=self.hass,
            throttle=throttle,
            sidecar_path=sidecar_path,
            dedup_dir=dedup_dir,
            panel=self._art_panel_size(),
            rotation=await self._async_art_rotation(),
        )

        # Reflect the new art and fetch the (delayed) TV-side thumbnails.
        if result.get("uploaded"):
            for content_id in result["uploaded"]:
                self.hass.async_create_task(self._retry_new_thumbnail(content_id))

        self._log.info(
            "Frame Art: batch upload from %s — %d uploaded, %d skipped, %d failed",
            folder,
            len(result.get("uploaded", [])),
            result.get("skipped", 0),
            len(result.get("failed", [])),
        )
        return result

    async def _retry_new_thumbnail(self, content_id: str) -> None:
        """Fetch a just-uploaded image's thumbnail once the TV has built it.

        Right after an upload the TV hasn't finished generating the thumbnail,
        so the immediate batch download fails for it. Retry this one content_id
        with a back-off (well past the TV's typical generation delay), stopping
        as soon as it's available so the gallery fills in without waiting for an
        unrelated later refresh.
        """
        # ~6.5 min total: covers the multi-minute generation delay seen in logs.
        retry_delays = [15, 30, 60, 120, 180]
        self._thumbnail_retry_pending.add(content_id)
        try:
            for delay in retry_delays:
                await asyncio.sleep(delay)
                try:
                    result = await self.async_art_get_thumbnail(content_id)
                except Exception as ex:  # noqa: BLE001 - best-effort retry
                    self._log.debug(
                        "Frame Art: delayed thumbnail retry for %s errored: %s",
                        content_id,
                        ex,
                    )
                    continue
                if result and not result.get("error"):
                    self._log.info(
                        "Frame Art: thumbnail for %s is now available (delayed retry)",
                        content_id,
                    )
                    return
        finally:
            self._thumbnail_retry_pending.discard(content_id)
        # Only now has the TV genuinely failed to produce it.
        self._log.warning(
            "Frame Art: thumbnail for %s still unavailable after %d delayed "
            "retries over ~%d minutes — the TV never generated it",
            content_id,
            len(retry_delays),
            sum(retry_delays) // 60,
        )

    async def async_art_delete(self, content_id: str) -> dict:
        """Delete an uploaded piece of artwork."""
        if not await self._ensure_frame_tv_check():
            self._log.warning("Frame TV art mode is not supported on this device")
            return {"error": "Frame TV not supported"}
        if not content_id.startswith("MY"):
            return {"error": "Can only delete user-uploaded content (MY-*)"}
        try:
            confirmed = await self._art_api.delete(content_id)
            if not confirmed:
                # delete() is False when the TV never confirmed the removal
                # (a silent channel or its cooldown): don't claim success (#401).
                return {"error": "no answer from the TV"}
            return {"success": True}
        except Exception as ex:
            self._log.error("Error deleting artwork: %s", ex)
            return {"error": str(ex)}

    async def async_art_get_thumbnail(
        self, content_id: str, save_to_file: bool = True, force_download: bool = False
    ) -> dict:
        """Get thumbnail for a specific piece of artwork.

        If save_to_file is True, saves the thumbnail to:
        - <private Frame Art folder>/personal/ for user-uploaded images (MY_F*)
        - <private Frame Art folder>/store/ for Samsung Art Store images (SAM-*)
        - <private Frame Art folder>/other/ for other content types

        If force_download is False, checks if file already exists before downloading.
        """
        if not await self._ensure_frame_tv_check():
            self._log.warning("Frame TV art mode is not supported on this device")
            result = {"error": "Frame TV not supported"}
            self._store_art_result(result)
            return result

        try:
            import os

            # Determine subdirectory and file path based on content type
            if content_id.startswith("MY_F"):
                subdir = "personal"
            elif content_id.startswith("SAM-"):
                subdir = "store"
            else:
                subdir = "other"

            # Create directory path
            www_path = art_dir(self.hass, self._entry_id, subdir)
            file_name = f"{content_id.replace(':', '_')}.jpg"
            file_path = os.path.join(www_path, file_name)

            # Check if file already exists (unless force_download=True)
            if save_to_file and not force_download:

                def _check_file_exists():
                    return os.path.isfile(file_path)

                file_exists = await self.hass.async_add_executor_job(_check_file_exists)

                if file_exists:
                    self._log.debug(
                        "Thumbnail already exists for %s, skipping download", content_id
                    )
                    result = {
                        "service": "art_get_thumbnail",
                        "content_id": content_id,
                        "thumbnail_url": art_url(
                            self.hass, self._entry_id, f"{subdir}/{file_name}"
                        ),
                        "thumbnail_path": file_path,
                        "subdirectory": subdir,
                        "cached": True,
                        "message": "File already exists",
                    }
                    self._store_art_result(result)
                    return result

            # Download thumbnail with improved retry logic
            max_retries = 3
            retry_delays = [1, 2, 5]  # Progressive delays (aligned with sensor.py)
            thumbnail_data = None
            last_error = None

            for attempt in range(max_retries):
                try:
                    self._log.debug(
                        "Downloading thumbnail for %s (attempt %d/%d)",
                        content_id,
                        attempt + 1,
                        max_retries,
                    )
                    thumbnail_data = await self._art_api.get_thumbnail(content_id)

                    if thumbnail_data and len(thumbnail_data) > 0:
                        self._log.debug(
                            "Successfully downloaded thumbnail for %s (%d bytes)",
                            content_id,
                            len(thumbnail_data),
                        )
                        break
                    else:
                        last_error = "No thumbnail data received"
                        self._log.debug(
                            "No data for %s on attempt %d", content_id, attempt + 1
                        )
                except Exception as retry_ex:
                    last_error = str(retry_ex)
                    self._log.debug(
                        "Error downloading %s on attempt %d: %s",
                        content_id,
                        attempt + 1,
                        retry_ex,
                    )

                # Wait before retry (except on last attempt)
                if attempt < max_retries - 1:
                    await asyncio.sleep(retry_delays[attempt])

            if thumbnail_data and len(thumbnail_data) > 0:
                import base64

                encoded = base64.b64encode(thumbnail_data).decode("utf-8")
                result = {
                    "service": "art_get_thumbnail",
                    "content_id": content_id,
                    "thumbnail_base64": encoded,
                    "size": len(thumbnail_data),
                }

                # Save to file for Lovelace access
                if save_to_file:
                    try:

                        def _write_thumbnail():
                            os.makedirs(www_path, exist_ok=True)
                            with open(file_path, "wb") as f:
                                f.write(thumbnail_data)
                            return file_name, file_path, subdir

                        # Run file I/O in executor to avoid blocking
                        file_name, file_path, subdir = (
                            await self.hass.async_add_executor_job(_write_thumbnail)
                        )

                        # Add URL to result
                        result["thumbnail_url"] = art_url(
                            self.hass, self._entry_id, f"{subdir}/{file_name}"
                        )
                        result["thumbnail_path"] = file_path
                        result["subdirectory"] = subdir
                        self._log.debug("Saved thumbnail to %s", file_path)
                    except Exception as file_ex:
                        self._log.warning(
                            "Could not save thumbnail to file: %s", file_ex
                        )

                self._store_art_result(result)
                return result

            # All retries failed. For a just-uploaded image this is an
            # expected step, not a fault: the TV takes 30 s to several minutes
            # to generate the thumbnail, and _retry_new_thumbnail is already
            # waiting it out — 11 such WARNINGs in one hour on a maintainer's
            # install, every one of which ended with the thumbnail arriving.
            # Warn only when nothing is going to try again.
            error_msg = f"Failed after {max_retries} attempts: {last_error}"
            log = (
                self._log.debug
                if content_id in self._thumbnail_retry_pending
                else self._log.warning
            )
            log("Could not download thumbnail for %s: %s", content_id, error_msg)
            result = {"error": error_msg, "content_id": content_id}
            self._store_art_result(result)
            return result

        except Exception as ex:
            self._log.error("Error getting thumbnail for %s: %s", content_id, ex)
            result = {"error": str(ex), "content_id": content_id}
            self._store_art_result(result)
            return result

    async def _cleanup_orphan_thumbnails(
        self,
        valid_content_ids: set,
        favorites_only: bool = False,
        personal_only: bool = False,
        category_id: str | None = None,
    ) -> list:
        """Remove local thumbnail files that are no longer in the artwork list.

        Args:
            valid_content_ids: Set of content IDs that should be kept
            favorites_only: If True, only clean store/ directory (favorites are SAM-* images)
            personal_only: If True, only clean personal/ directory
            category_id: If set, determine which directory to clean based on category

        Returns:
            List of removed file paths
        """
        removed_files = []

        # Determine which directories to clean
        dirs_to_clean = []
        base_path = art_dir(self.hass, self._entry_id)

        if favorites_only:
            # Favorites are typically SAM-* (store) images
            dirs_to_clean = [("store", os.path.join(base_path, "store"))]
        elif personal_only:
            # Personal photos are MY_F* images
            dirs_to_clean = [("personal", os.path.join(base_path, "personal"))]
        elif category_id:
            # Determine based on category
            if category_id == "MY-C0002":  # Personal photos
                dirs_to_clean = [("personal", os.path.join(base_path, "personal"))]
            elif category_id == "MY-C0004":  # Favorites (mostly store)
                dirs_to_clean = [("store", os.path.join(base_path, "store"))]
            else:
                # Clean all directories for other categories
                dirs_to_clean = [
                    ("personal", os.path.join(base_path, "personal")),
                    ("store", os.path.join(base_path, "store")),
                    ("other", os.path.join(base_path, "other")),
                ]
        else:
            # Clean all directories
            dirs_to_clean = [
                ("personal", os.path.join(base_path, "personal")),
                ("store", os.path.join(base_path, "store")),
                ("other", os.path.join(base_path, "other")),
            ]

        def _do_cleanup():
            """Synchronous cleanup function to run in executor."""
            removed = []
            for subdir_name, dir_path in dirs_to_clean:
                if not os.path.exists(dir_path):
                    continue

                try:
                    for filename in os.listdir(dir_path):
                        if not filename.endswith(".jpg"):
                            continue

                        # Extract content_id from filename (remove .jpg extension)
                        content_id = filename[:-4]

                        # Check if this content_id is still valid
                        if content_id not in valid_content_ids:
                            file_path = os.path.join(dir_path, filename)
                            try:
                                os.remove(file_path)
                                removed.append(
                                    {
                                        "content_id": content_id,
                                        "path": file_path,
                                        "subdirectory": subdir_name,
                                    }
                                )
                                self._log.info(
                                    "Removed orphan thumbnail: %s", file_path
                                )
                            except OSError as ex:
                                self._log.warning(
                                    "Failed to remove orphan thumbnail %s: %s",
                                    file_path,
                                    ex,
                                )
                except OSError as ex:
                    self._log.warning("Error scanning directory %s: %s", dir_path, ex)

            return removed

        try:
            removed_files = await self.hass.async_add_executor_job(_do_cleanup)
            if removed_files:
                self._log.info("Cleaned up %d orphan thumbnail(s)", len(removed_files))
        except Exception as ex:
            self._log.error("Error during orphan thumbnail cleanup: %s", ex)

        return removed_files

    async def async_art_get_thumbnails_batch(
        self,
        category_id: str | None = None,
        favorites_only: bool = False,
        personal_only: bool = False,
        force_download: bool = False,
        cleanup_orphans: bool = True,
    ) -> dict:
        """Download thumbnails for multiple artworks.

        Downloads thumbnails for:
        - All favorites (if favorites_only=True)
        - All personal images (if personal_only=True)
        - All artworks in a specific category (if category_id provided)
        - All artworks (if no filters specified)

        Saves thumbnails to organized subdirectories:
        - <private Frame Art folder>/personal/ for user-uploaded images (MY_F*)
        - <private Frame Art folder>/store/ for Samsung Art Store images (SAM-*)
        - <private Frame Art folder>/other/ for other content types

        If force_download=False, skips files that already exist.
        If cleanup_orphans=True, removes local files not in the current artwork list.
        """
        if not await self._ensure_frame_tv_check():
            self._log.warning("Frame TV art mode is not supported on this device")
            result = {"error": "Frame TV not supported"}
            self._store_art_result(result)
            return result

        try:
            # Get artwork list based on filters
            if favorites_only:
                # Get favorites (category 4 = MY-C0004)
                artwork_list = await self._art_api.available("MY-C0004", strict=True)
            elif personal_only:
                # Get personal photos (category 2 = MY-C0002)
                artwork_list = await self._art_api.available("MY-C0002", strict=True)
            elif category_id:
                # Get specific category
                artwork_list = await self._art_api.available(category_id, strict=True)
            else:
                # Get all artworks
                artwork_list = await self._art_api.available(strict=True)

            # The TV did not answer (asleep, art channel recovering): we know
            # nothing about its library, so delete nothing. Treating this as
            # an empty list wiped all 16 personal thumbnails of a sleeping
            # Frame from an automation run 20 min after an HA restart.
            if artwork_list is None:
                self._log.warning(
                    "art_get_thumbnails_batch: the TV did not return its artwork "
                    "list (asleep or art channel unavailable); nothing downloaded "
                    "or deleted"
                )
                result = {
                    "service": "art_get_thumbnails_batch",
                    "success": False,
                    "error": "TV did not return its artwork list; nothing deleted",
                }
                self._store_art_result(result)
                return result

            # Build set of valid content IDs (empty set if the TV reports no
            # artworks at all for this filter, e.g. after a factory reset wipes
            # all personal photos -- that's a legitimate signal that every
            # locally cached file for this category is now an orphan, not a
            # reason to skip cleanup).
            valid_content_ids = {
                artwork.get("content_id")
                for artwork in artwork_list
                if artwork.get("content_id")
            }

            # Cleanup orphans if requested
            removed_files = []
            if cleanup_orphans:
                removed_files = await self._cleanup_orphan_thumbnails(
                    valid_content_ids, favorites_only, personal_only, category_id
                )

            if not artwork_list:
                result = {
                    "service": "art_get_thumbnails_batch",
                    "success": False,
                    "message": "No artworks found",
                    "downloaded": 0,
                    "skipped": 0,
                    "failed": 0,
                    "removed": len(removed_files),
                    "removed_list": removed_files,
                }
                self._store_art_result(result)
                return result

            # Download thumbnails with progress tracking
            downloaded = []
            skipped = []
            failed = []
            total = len(artwork_list)

            self._log.info(
                "Starting batch thumbnail download for %d artworks "
                "(force_download=%s, cleanup_orphans=%s, "
                "batch_capable=%s)",
                total,
                force_download,
                cleanup_orphans,
                self._art_api._supports_thumbnail_list,
            )

            # The art channel serializes requests and, after a wedge, refuses
            # them for a recovery cooldown (30 s doubling to 240 s). Without
            # this the loop ploughed on through the cooldown: every remaining
            # image failed in ~3 s (13 of 16 on a Frame that had just woken).
            # Pause for the cooldown, retry the image that was cut off, then
            # resume. Give up only after a few pauses or a long total wait.
            max_pauses = 3
            max_total_wait = 300.0
            pauses = 0
            total_wait = 0.0
            not_processed: list[str] = []
            items = [a for a in artwork_list if a.get("content_id")]
            retried_after_pause: set[str] = set()
            idx = 0
            while idx < len(items):
                content_id = items[idx]["content_id"]

                pause = self._art_api.recovery_remaining
                if pause > 0:
                    wait = pause + 2
                    if pauses >= max_pauses or total_wait + wait > max_total_wait:
                        not_processed = [a["content_id"] for a in items[idx:]]
                        self._log.warning(
                            "Batch thumbnail download: the art channel is still "
                            "recovering after %d pause(s) (%.0fs); stopping with "
                            "%d image(s) not processed — run it again later",
                            pauses,
                            total_wait,
                            len(not_processed),
                        )
                        break
                    pauses += 1
                    total_wait += wait
                    self._log.info(
                        "Batch thumbnail download: art channel recovering, "
                        "pausing %.0fs before resuming (%d/%d done)",
                        wait,
                        idx,
                        len(items),
                    )
                    await asyncio.sleep(wait)

                try:
                    self._log.debug(
                        "Processing thumbnail %d/%d: %s", idx + 1, total, content_id
                    )

                    # Download with file existence check (unless force_download)
                    result = await self.async_art_get_thumbnail(
                        content_id, save_to_file=True, force_download=force_download
                    )

                    if "error" in result:
                        # Cut off by a wedge mid-download: retry this image once
                        # after the pause instead of counting it as failed.
                        if (
                            self._art_api.recovery_remaining > 0
                            and content_id not in retried_after_pause
                        ):
                            retried_after_pause.add(content_id)
                            continue
                        failed.append(
                            {"content_id": content_id, "error": result.get("error")}
                        )
                    elif result.get("cached"):
                        skipped.append(
                            {
                                "content_id": content_id,
                                "url": result.get("thumbnail_url"),
                                "path": result.get("thumbnail_path"),
                                "subdirectory": result.get("subdirectory"),
                                "reason": "Already exists",
                            }
                        )
                    else:
                        downloaded.append(
                            {
                                "content_id": content_id,
                                "url": result.get("thumbnail_url"),
                                "path": result.get("thumbnail_path"),
                                "subdirectory": result.get("subdirectory"),
                                "size": result.get("size"),
                            }
                        )

                    # Shorter delay between downloads
                    await asyncio.sleep(0.05)

                except Exception as ex:
                    self._log.warning(
                        "Failed to process thumbnail for %s: %s", content_id, ex
                    )
                    failed.append({"content_id": content_id, "error": str(ex)})
                idx += 1

            # Build summary with metadata
            result = {
                "service": "art_get_thumbnails_batch",
                "success": not not_processed,
                "total_artworks": total,
                "not_processed": len(not_processed),
                "not_processed_list": not_processed,
                "pauses": pauses,
                "downloaded": len(downloaded),
                "skipped": len(skipped),
                "failed": len(failed),
                "removed": len(removed_files),
                "downloaded_list": downloaded,
                "skipped_list": skipped,
                "failed_list": failed,
                "removed_list": removed_files,
                "filters": {
                    "category_id": category_id,
                    "favorites_only": favorites_only,
                    "personal_only": personal_only,
                    "force_download": force_download,
                    "cleanup_orphans": cleanup_orphans,
                },
            }

            self._log.info(
                "Batch thumbnail download complete: %d downloaded, %d skipped "
                "(already exist), %d failed, %d not processed, %d removed out of "
                "%d total (%d pause(s) for art channel recovery)",
                len(downloaded),
                len(skipped),
                len(failed),
                len(not_processed),
                len(removed_files),
                total,
                pauses,
            )

            self._store_art_result(result)
            return result

        except Exception as ex:
            self._log.error("Error in batch thumbnail download: %s", ex)
            result = {
                "service": "art_get_thumbnails_batch",
                "error": str(ex),
            }
            self._store_art_result(result)
            return result
            self._store_art_result(result)
            return result

    async def async_art_set_brightness(
        self, brightness: int, wake: bool = True
    ) -> dict:
        """Set Art Mode brightness.

        Accepts brightness 0-100 from UI and converts to TV's 0-10 scale.
        ``wake`` false leaves a TV that is not showing Art Mode alone, as in
        ``async_art_select_image``.
        """
        if not await self._ensure_frame_tv_check():
            self._log.warning("Frame TV art mode is not supported on this device")
            return {"error": "Frame TV not supported"}

        if not wake and self._art_mode_is_on() is not True:
            self._log.debug(
                "Frame Art: not setting the brightness — Art Mode is not on and "
                "wake is off"
            )
            return {"skipped": True, "reason": "art_mode_off"}

        # Ensure TV is on and in Art Mode
        if not await self._ensure_art_mode_ready():
            return {"error": "Failed to turn on TV"}

        try:
            # 0-100 from the UI to the TV's 0-10 scale: 0 -> 0, 10 -> 1, ...,
            # 100 -> 10. 0 is the TV's own minimum (reported min "0", and
            # accepted by set_brightness on a 2023 Frame); any other value
            # rounds to at least 1 so a small slider move is not read as 0.
            if brightness == 0:
                tv_brightness = 0
            else:
                tv_brightness = max(1, min(10, round(brightness / 10)))

            self._log.debug(
                "Frame Art: Converting brightness %d -> %d (TV scale)",
                brightness,
                tv_brightness,
            )
            if not await self._art_api.set_brightness(tv_brightness):
                # False when the TV never answered (a silent channel or its
                # cooldown): don't claim success (#401).
                return {"error": "no answer from the TV"}
            return {
                "success": True,
                "brightness_ui": brightness,
                "brightness_tv": tv_brightness,
            }
        except Exception as ex:
            self._log.error("Error setting brightness: %s", ex)
            return {"error": str(ex)}

    async def async_art_get_brightness(self) -> dict:
        """Get Art Mode brightness.

        Returns brightness in both TV scale (0-10) and UI scale (0-100).
        """
        if not await self._ensure_frame_tv_check():
            self._log.warning("Frame TV art mode is not supported on this device")
            return {"error": "Frame TV not supported"}
        try:
            result = await self._art_api.get_brightness()
            # API may return a dict {"value": N} or a raw int depending on path
            tv_value = result.get("value") if isinstance(result, dict) else result
            if tv_value is not None:
                tv_value = int(tv_value)
            # Convert TV's 0-10 scale to 0-100 for UI
            ui_brightness = tv_value * 10 if tv_value is not None else None
            return {"brightness_tv": tv_value, "brightness_ui": ui_brightness}
        except Exception as ex:
            self._log.error("Error getting brightness: %s", ex)
            return {"error": str(ex)}

    async def async_art_set_color_temperature(
        self, color_temperature: int, wake: bool = True
    ) -> dict:
        """Set Art Mode color temperature.

        Accepts -5 to +5 (negative = warmer, 0 = neutral, positive = cooler).
        ``wake`` false leaves a TV that is not showing Art Mode alone.
        """
        if not await self._ensure_frame_tv_check():
            self._log.warning("Frame TV art mode is not supported on this device")
            return {"error": "Frame TV not supported"}

        if not wake and self._art_mode_is_on() is not True:
            self._log.debug(
                "Frame Art: not setting the colour temperature — Art Mode is "
                "not on and wake is off"
            )
            return {"skipped": True, "reason": "art_mode_off"}

        # Ensure TV is on and in Art Mode
        if not await self._ensure_art_mode_ready():
            return {"error": "Failed to turn on TV"}

        try:
            self._log.debug(
                "Frame Art: Setting color temperature to %d", color_temperature
            )
            if not await self._art_api.set_color_temperature(color_temperature):
                # False when the TV never answered (a silent channel or its
                # cooldown): don't claim success (#401).
                return {"error": "no answer from the TV"}
            return {
                "success": True,
                "color_temperature": color_temperature,
            }
        except Exception as ex:
            self._log.error("Error setting color temperature: %s", ex)
            return {"error": str(ex)}

    async def async_art_get_color_temperature(self) -> dict:
        """Get Art Mode color temperature.

        Returns the value in the TV's native scale (typically -5 to +5).
        """
        if not await self._ensure_frame_tv_check():
            self._log.warning("Frame TV art mode is not supported on this device")
            return {"error": "Frame TV not supported"}
        try:
            result = await self._art_api.get_color_temperature()
            # API may return a dict {"value": N} or a raw int depending on path
            value = result.get("value") if isinstance(result, dict) else result
            if value is not None:
                value = int(value)
            return {"color_temperature": value}
        except Exception as ex:
            self._log.error("Error getting color temperature: %s", ex)
            return {"error": str(ex)}

    async def async_art_change_matte(
        self,
        content_id: str,
        matte_id: str,
        wake: bool = True,
    ) -> dict:
        """Change the matte/frame style for artwork.

        ``wake`` false leaves a TV that is not showing Art Mode alone.
        """
        if not await self._ensure_frame_tv_check():
            self._log.warning("Frame TV art mode is not supported on this device")
            return {"error": "Frame TV not supported"}

        if not wake and self._art_mode_is_on() is not True:
            self._log.debug(
                "Frame Art: not changing the matte — Art Mode is not on and "
                "wake is off"
            )
            return {"skipped": True, "reason": "art_mode_off"}

        # Ensure TV is on and in Art Mode
        if not await self._ensure_art_mode_ready():
            return {"error": "Failed to turn on TV"}

        try:
            if not await self._art_api.change_matte(content_id, matte_id):
                # False when the TV never answered (a silent channel or its
                # cooldown): don't claim success (#401).
                return {"error": "no answer from the TV"}
            return {"success": True}
        except Exception as ex:
            self._log.error("Error changing matte: %s", ex)
            return {"error": str(ex)}

    async def async_art_set_photo_filter(
        self,
        content_id: str,
        filter_id: str,
    ) -> dict:
        """Apply a photo filter to artwork."""
        if not await self._ensure_frame_tv_check():
            self._log.warning("Frame TV art mode is not supported on this device")
            return {"error": "Frame TV not supported"}
        try:
            if not await self._art_api.set_photo_filter(content_id, filter_id):
                # False when the TV never answered (a silent channel or its
                # cooldown): don't claim success (#401).
                return {"error": "no answer from the TV"}
            return {"success": True}
        except Exception as ex:
            self._log.error("Error setting photo filter: %s", ex)
            return {"error": str(ex)}

    async def async_art_get_photo_filter_list(self) -> dict:
        """Get list of available photo filters."""
        if not await self._ensure_frame_tv_check():
            self._log.warning("Frame TV art mode is not supported on this device")
            return {"error": "Frame TV not supported"}
        try:
            filters = await self._art_api.get_photo_filter_list()
            self._log.info("%s - Available photo filters: %s", self.entity_id, filters)
            return {"filters": filters}
        except Exception as ex:
            self._log.error("Error getting photo filter list: %s", ex)
            return {"error": str(ex)}

    async def async_art_get_matte_list(self) -> dict:
        """Get list of available matte styles."""
        if not await self._ensure_frame_tv_check():
            self._log.warning("Frame TV art mode is not supported on this device")
            return {"error": "Frame TV not supported"}
        try:
            matte = await self._art_api.get_matte_list(include_color=True)
            if matte is None:
                return {"error": "The TV did not answer get_matte_list"}
            matte_types, matte_colors = matte
            result = {"matte_types": matte_types, "matte_colors": matte_colors}
            self._log.info(
                "%s - Available matte types: %s | Available matte colors: %s",
                self.entity_id,
                matte_types,
                matte_colors,
            )
            return result
        except Exception as ex:
            self._log.error("Error getting matte list: %s", ex)
            return {"error": str(ex)}

    async def async_art_get_device_info(self) -> dict:
        """Return the art-app's capability flags, orientation and picture mode."""
        if not await self._ensure_frame_tv_check():
            self._log.warning("Frame TV art mode is not supported on this device")
            return {"error": "Frame TV not supported"}
        try:
            return {
                "device_info": await self._art_api.get_device_info(),
                "rotation": await self._art_api.get_current_rotation(),
                "art_picture_mode": await self._art_api.get_art_picture_mode(),
            }
        except Exception as ex:
            self._log.error("Error getting art device info: %s", ex)
            return {"error": str(ex)}

    async def async_art_set_picture_mode(self, art_picture_mode: int) -> dict:
        """Set the Art Mode picture type (raw platform value)."""
        if not await self._ensure_frame_tv_check():
            self._log.warning("Frame TV art mode is not supported on this device")
            return {"error": "Frame TV not supported"}
        try:
            if not await self._art_api.set_art_picture_mode(art_picture_mode):
                return {"error": "The TV did not confirm the picture mode"}
            return {"success": True, "art_picture_mode": art_picture_mode}
        except Exception as ex:
            self._log.error("Error setting art picture mode: %s", ex)
            return {"error": str(ex)}

    async def async_art_restart_app(self, delay: float = 3.0) -> dict:
        """Stop and relaunch the TV's Art Mode app.

        The art API has no reset verb — its only reset is reset_brightness.
        But Art Mode is an ordinary Tizen app, org.tizen.art-app, and the
        remote WebSocket exposes ms.application.stop and ms.application.start,
        so the app can be cycled without cutting the TV's power. That is the
        software equivalent of the unplug-and-replug that unwedges a Frame
        whose art app has stopped answering (#326, #337).

        Experimental. org.tizen.art-app is a built-in app and Tizen may
        decline to stop one, in which case the TV accepts the command and
        nothing happens; turn on debug logging to see its answer on the
        control channel. The panel may also go dark for the delay between the
        two commands. The returned dict reports each step separately, so a
        stop that went out but a start that did not is visible as such.
        """
        result: dict[str, Any] = {
            "service": "art_restart_app",
            "app_id": ART_APP_ID,
            "delay": delay,
        }
        if not await self._ensure_frame_tv_check():
            result["error"] = "Frame TV not supported"
            self._store_art_result(result)
            return result

        try:
            stopped = await self.hass.async_add_executor_job(
                self._ws.stop_app, ART_APP_ID
            )
            result["stopped"] = bool(stopped)
            if not stopped:
                result["error"] = (
                    "ms.application.stop could not be sent — the TV's control "
                    "channel is down or dropped the command (see the log). "
                    "Turn the TV on, wait for the integration to reconnect, "
                    "then try again."
                )
                self._store_art_result(result)
                return result

            # The art channel belongs to the app we just stopped. Drop it now
            # so the next art request opens a fresh socket to the new instance
            # instead of waiting out the dead one's timeouts. Never let this
            # step keep the relaunch from happening: an art app left stopped
            # is worse than a stale socket.
            try:
                await self._art_api.close()
            except Exception as ex:  # noqa: BLE001 - reported, never fatal
                self._log.debug("Could not close the art socket: %s", ex)
                result["art_socket_close_failed"] = str(ex)

            if delay > 0:
                await asyncio.sleep(delay)

            started = await self.hass.async_add_executor_job(
                self._ws.start_app, ART_APP_ID
            )
            result["started"] = bool(started)
            if not started:
                result["error"] = (
                    "The art app was stopped but ms.application.start could "
                    "not be sent: the control channel dropped in between. "
                    "Use the TV's own remote to go back to Art Mode."
                )
            self._store_art_result(result)
            return result
        except Exception as ex:
            self._log.error("Error restarting the art app: %s", ex)
            result["error"] = str(ex)
            self._store_art_result(result)
            return result

    async def async_art_recover(self, delay: float = 6.0) -> dict:
        """Press KEY_POWER once to revive a wedged Art Mode channel (#12).

        On some Frames the art app stops answering: the socket still connects
        but ``ms.channel.ready`` never arrives and every art request times out.
        No socket-level recovery revives a crashed app, and ``art_restart_app``
        (``ms.application.stop``/``start``) does nothing on 2020 models — only a
        short KEY_POWER, or opening the app by hand, brings it back. This is for
        TVs that have no other way to reach Art Mode (no IP Control paired).

        KEY_POWER *toggles* Art Mode on a Frame, so pressing it while the TV is
        already in Art Mode turns the panel off. This therefore refuses when
        Art Mode is confirmed on, and when the TV is off (where the press would
        power it on instead): it is meant for "TV on, not in art, art channel
        stuck". It presses once with a short cooldown, waits ``delay`` seconds,
        then reports whether Art Mode came back.
        """
        result: dict[str, Any] = {"service": "art_recover", "delay": delay}
        if not await self._ensure_frame_tv_check():
            result["error"] = "Frame TV not supported"
            self._store_art_result(result)
            return result
        if self.state != STATE_ON:
            result["error"] = (
                "The TV is off — turn it on first. This only unsticks a wedged "
                "art channel on a powered TV; it will not power the TV on."
            )
            self._store_art_result(result)
            return result
        if self._art_mode_is_on() is True:
            result["error"] = (
                "The TV is already in Art Mode; a KEY_POWER would turn the "
                "panel off, so it was not sent."
            )
            self._store_art_result(result)
            return result
        now = time.monotonic()
        if now < getattr(self, "_art_recover_cooldown_until", 0.0):
            result["error"] = (
                "Art recover was used moments ago; wait a few seconds before "
                "retrying so the TV can settle."
            )
            self._store_art_result(result)
            return result
        self._art_recover_cooldown_until = now + 15.0

        sent = await self.async_send_command("KEY_POWER")
        result["key_power_sent"] = bool(sent)
        if not sent:
            result["error"] = (
                "KEY_POWER could not be sent — the TV's control channel is "
                "down or dropped the command."
            )
            self._store_art_result(result)
            return result

        # Drop the stale art socket so the readback opens a fresh one to the
        # revived app instead of waiting out the dead one's timeouts.
        try:
            await self._art_api.close()
        except Exception as ex:  # noqa: BLE001 - reported, never fatal
            self._log.debug("Could not close the art socket: %s", ex)
            result["art_socket_close_failed"] = str(ex)

        if delay > 0:
            await asyncio.sleep(delay)

        recovered = self._art_mode_is_on() is True
        result["art_mode_on"] = recovered
        result["recovered"] = recovered
        if not recovered:
            result["note"] = (
                "KEY_POWER was sent but Art Mode is not confirmed yet: give the "
                "TV a few more seconds, or the stuck channel may not have been "
                "the art app. Check the Frame Art sensor."
            )
        self._store_art_result(result)
        return result

    async def async_art_set_favourite(
        self,
        content_id: str,
        status: str = "on",
    ) -> dict:
        """Add or remove artwork from favourites."""
        if not await self._ensure_frame_tv_check():
            self._log.warning("Frame TV art mode is not supported on this device")
            return {"error": "Frame TV not supported"}
        try:
            confirmed = await self._art_api.set_favourite(content_id, status)
            if not confirmed:
                # set_favourite returns False/None when the TV never confirmed
                # (a silent channel or its cooldown): don't claim success (#401).
                return {"error": "no answer from the TV"}
            return {"success": True}
        except Exception as ex:
            self._log.error("Error setting favourite status: %s", ex)
            return {"error": str(ex)}

    def _get_active_slideshow_api(self) -> str:
        """Return the slideshow API name the TV is known to speak.

        Reads the value persisted in entry data by the coordinator's
        one-shot detection. Falls back to ``"slideshow"`` (the modern
        Frame TV API, used by 2024+ models) when detection hasn't run
        yet or was inconclusive — this preserves the historical default
        behavior for users upgrading from earlier releases.
        """
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        if entry is None:
            return "slideshow"
        return entry.data.get(CONF_SLIDESHOW_API) or "slideshow"

    async def _set_slideshow_via_active_api(
        self,
        duration_minutes: int,
        shuffle: bool,
        category_id: int | str,
        sub_category_id: str | None = None,
    ) -> bool:
        """Route a slideshow SET call to whichever API the TV speaks.

        Called by both art_set_slideshow and art_set_auto_rotation —
        the two service names are aliases that target the same TV
        feature; the integration just sends the request to the
        endpoint the TV actually responds to (detected and persisted
        by the coordinator).

        Returns whether the TV acknowledged the request.
        """
        active_api = self._get_active_slideshow_api()
        self._log.debug(
            "Frame Art: routing slideshow set via %r API "
            "(duration=%d min, shuffle=%s, category=%s, sub_category=%s)",
            active_api,
            duration_minutes,
            shuffle,
            category_id,
            sub_category_id,
        )
        if active_api == "auto_rotation":
            return await self._art_api.set_auto_rotation_status(
                duration_minutes, shuffle, category_id, sub_category_id
            )
        return await self._art_api.set_slideshow_status(
            duration_minutes, shuffle, category_id, sub_category_id
        )

    async def _get_slideshow_via_active_api(self) -> dict | None:
        """Read the slideshow status back from whichever API the TV speaks."""
        if self._get_active_slideshow_api() == "auto_rotation":
            return await self._art_api.get_auto_rotation_status()
        return await self._art_api.get_slideshow_status()

    async def async_art_set_slideshow(
        self,
        duration: str,
        shuffle: bool = True,
        category_id: int | str = 2,
        sub_category_id: str | None = None,
        wake: bool = True,
    ) -> dict:
        """Configure slideshow settings.

        Duration accepts the named presets '3min', '15min', '1h', '12h',
        '1d', '7d', or any other integer-coercible string representing
        minutes (e.g. '30', '30min', '180'); '0' or 'off' stops the
        slideshow. The set of durations the TV actually supports varies
        by Frame model and firmware — values outside the TV's supported
        set may be silently ignored by the TV.

        ``category_id`` is either a My Collection number (2 = My Photos,
        4 = Favourites) or a full Art-app category
        id — together with ``sub_category_id`` that plays an Art Store
        collection, which is what the TV's own "Display All" does.

        The request is routed to ``slideshow_status`` or
        ``auto_rotation_status`` depending on what the coordinator
        detected the TV listens to. The response carries the status the
        TV reports after the write, so a request the TV accepted but did
        not apply is visible to the caller.

        ``wake`` false leaves a TV that is not showing Art Mode alone: the
        request otherwise powers it on and writes artModeOn. An automation
        that re-applied the slideshow after power-on did that to a 2025 Frame
        showing an app, and the TV left the app.
        """
        if not await self._ensure_frame_tv_check():
            self._log.warning("Frame TV art mode is not supported on this device")
            return {"error": "Frame TV not supported"}

        duration_minutes = _parse_slideshow_duration(duration)
        if duration_minutes is None:
            return {
                "error": (
                    f"Invalid duration: {duration!r}. "
                    "Use one of the presets (3min, 15min, 1h, 12h, 1d, 7d), "
                    "an integer number of minutes, or 'off'."
                )
            }

        if not wake and self._art_mode_is_on() is not True:
            self._log.debug(
                "Frame Art: not setting the slideshow — Art Mode is not on and "
                "wake is off"
            )
            return {"skipped": True, "reason": "art_mode_off"}

        # Ensure TV is on and in Art Mode
        if not await self._ensure_art_mode_ready():
            return {"error": "Failed to turn on TV"}

        try:
            acknowledged = await self._set_slideshow_via_active_api(
                duration_minutes, shuffle, category_id, sub_category_id
            )
        except Exception as ex:
            self._log.error("Error setting slideshow: %s", ex)
            return {"error": str(ex)}

        if not acknowledged:
            return {
                "error": (
                    "The TV refused or did not acknowledge the slideshow "
                    "request (see the log)"
                ),
                "api": self._get_active_slideshow_api(),
            }

        result = {
            "success": True,
            "duration": duration,
            "duration_minutes": duration_minutes,
            "api": self._get_active_slideshow_api(),
        }
        try:
            status = await self._get_slideshow_via_active_api()
        except Exception as ex:  # noqa: BLE001 - the write already succeeded
            self._log.debug("Frame Art: slideshow read-back failed: %s", ex)
            status = None
        if isinstance(status, dict):
            result["status"] = {
                key: status[key]
                for key in ("value", "category_id", "sub_category_id", "type")
                if key in status
            }
            kept = _slideshow_duration_kept(duration_minutes, status.get("value"))
            if kept is not None:
                # Measured on a 2023 Frame (QE32LS03C): any duration outside
                # 3, 15, 60, 720, 1440 and 10080 min is answered without an
                # error and the TV keeps its previous interval.
                self._log.warning(
                    "Frame Art: the TV kept its slideshow interval at %s min "
                    "instead of %s min; this Frame only accepts some durations "
                    "(3min, 15min, 1h, 12h, 1d, 7d)",
                    kept,
                    duration_minutes,
                )
                del result["success"]
                result["error"] = (
                    f"The TV kept the slideshow interval at {kept} min instead "
                    f"of {duration_minutes} min: it only accepts some durations "
                    "(3min, 15min, 1h, 12h, 1d, 7d)"
                )
        return result

    async def async_art_set_auto_rotation(
        self,
        duration: str,
        shuffle: bool = True,
        category_id: int | str = 2,
        sub_category_id: str | None = None,
        wake: bool = True,
    ) -> dict:
        """Configure auto rotation settings.

        Functionally identical to ``art_set_slideshow``: both service
        names are aliases that target the Frame TV's artwork rotation
        feature. The integration routes the request to whichever
        underlying Samsung API the TV responds to
        (``slideshow_status`` or ``auto_rotation_status``).
        """
        return await self.async_art_set_slideshow(
            duration, shuffle, category_id, sub_category_id, wake
        )

    async def _async_switch_entity(self, power_on: bool):
        """Switch on/off related configure HA entity."""

        if power_on:
            service_name = f"{HA_DOMAIN}.{SERVICE_TURN_ON}"
            conf_entity = CONF_SYNC_TURN_ON
        else:
            service_name = f"{HA_DOMAIN}.{SERVICE_TURN_OFF}"
            conf_entity = CONF_SYNC_TURN_OFF

        entity_list = self._get_option(conf_entity)
        if not entity_list:
            return

        for index, entity in enumerate(entity_list):
            if index >= MAX_CONTROLLED_ENTITY:
                self._log.warning(
                    "SamsungTV Smart - Maximum %s entities can be controlled",
                    MAX_CONTROLLED_ENTITY,
                )
                break
            if entity:
                await _async_call_service(self.hass, service_name, entity)

        return


async def _async_call_service(
    hass,
    service_name,
    entity_id,
    variable_data=None,
):
    """Call a HA service."""
    service_data = {
        CONF_SERVICE: service_name,
        CONF_SERVICE_ENTITY_ID: entity_id,
    }

    if variable_data:
        service_data[CONF_SERVICE_DATA] = variable_data

    try:
        await async_call_from_config(
            hass,
            service_data,
            blocking=False,
            validate_config=True,
        )
    except HomeAssistantError as ex:
        _LOGGER.error("SamsungTV Smart - error %s", ex)

    return
