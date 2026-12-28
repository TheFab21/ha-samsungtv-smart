"""Local quick-settings channel of the TV (``com.samsung.tv.mobilebff``).

The TV's launcher publishes its quick settings on this MSF WebSocket channel:
each setting is a "layer" with its elements and the index of the current one.
The picture-mode layer is the only local source of the modes the CURRENT
INPUT offers — IP Control can set a mode but cannot list them, and the
SmartThings cloud list lagged or missed modes (FILMMAKER MODE absent on a
Frame 2024 while the TV offered it).

Measured on a Frame 2024 (QE55LS03D, two probes, Nov 2026):

* the channel accepts a connection WITHOUT the remote-control token, like the
  Art channel, and answers at once — no on-screen authorization;
* ``get.settings.data`` returns 22 layers (~40 kB); the picture-mode one is
  ``s/setting.layer.picturemode`` with elements
  ``s/setting.layer.picturemode@<Id>`` (``Dynamic``, ``Standard``, ``Eco``,
  ``Movie``, ``FilmMaker``), the localized label in ``subTitle`` and the
  current one at ``current_element_index`` (followed Dynamic -> Movie ->
  Standard as the mode was changed with the remote);
* a change is pushed as ``event.setting.update`` carrying only the changed
  layers, within a second of the remote press; an input switch pushed the
  new list (TV: 5 modes; HDMI: 4, no FILMMAKER MODE);
* ``notify.update`` arrives every ~3 s while the TV is on, whether anything
  changed or not, so it is NOT used as a trigger to re-read the 40 kB list.

Only reads are sent. ``set.settings.data`` exists in the firmware but is not
used: IP Control already sets the picture mode with a verified answer.
"""

from __future__ import annotations

import asyncio
import base64
from collections.abc import Callable
from dataclasses import dataclass
import json
import logging
import re
import ssl
from typing import Any

import aiohttp

_LOGGER = logging.getLogger(__name__)

CHANNEL = "com.samsung.tv.mobilebff"
EVENT = "/sec/tv/appdata/mobilebff"
PICTURE_MODE_LAYER = "s/setting.layer.picturemode"
SOUND_OUTPUT_LAYER = "s/setting.layer.soundoutput"

# Local display-registers vconf read on the MobileBFF channel. Reading it once
# also subscribes to pushes (seqId "0"), so the ambient-light level follows the
# room without polling. The value is a JSON string of registers; LUXL is the
# ambient-light index (0 in the dark, higher in a lit room) — a device-specific
# level, not lux. Confirmed on a 2024 Frame (Tizen 9).
POWER_VCONF_KEY = "memory/ave/powerconsumption"
VCONF_READ_STRING = "request.vconf.info.string"
_AMBIENT_LIGHT_FIELD = "LUXL"

# Seconds to wait for ms.channel.connect after the socket opens.
CONNECT_TIMEOUT = 10
# Reconnect backoff after a lost or refused connection.
RETRY_MIN = 5
RETRY_MAX = 120
# How often to re-check whether the TV is on while it is not.
IDLE_CHECK = 15
# get.apptiles is sent once per connection. A Frame reached while it is still
# switching out of Art Mode can answer it with no tiles (or not at all), and the
# app list then stayed empty until the channel reconnected: every app source
# was "Unsupported" and app launches did nothing. Ask again after these delays
# (seconds) until tiles arrive or the connection closes.
APP_TILES_RETRY_DELAYS = (5, 15, 30, 60)
# The same for get.extsources: a Frame 2026 reached ten seconds after it came on
# had not listed its inputs five seconds later. Nothing else asks again: the
# periodic re-read is skipped while the list is empty.
SOURCES_RETRY_DELAYS = (5, 15, 30, 60)
# Handshakes the TV answered without accepting (unauthorized, timeOut, no
# connect) before giving up until the entry is reloaded. Measured TVs accept
# at once; one that refuses may be showing an authorization prompt for each
# attempt, which must not repeat every couple of minutes.
MAX_REFUSALS = 3

# Quick-settings ids that differ from the OCF name pictureModeControl takes.
_OCF_BY_SETTING_ID = {"FilmMaker": "FilmmakerMode"}
# While its input carries HDR, a 2023 S90C (QE65S90C, 23_PTM_QD_T09) lists the
# HDR variant of every mode under an id of its own: DynamicHdr, StandardHdr,
# EcoHdr, MovieHdr, FilmMakerHdr. pictureModeControl spells the same variants
# DynamicHDR ... FilmmakerModeHDR, and refuses the quick-settings spelling.
_SETTING_ID_HDR_SUFFIX = "hdr"


# The short id of an HDMI input: HDMI2, HDMI4.
_HDMI_SHORT_ID = re.compile(r"^HDMI[0-9]+$")

# Outcomes of SamsungMobileBFF.async_apply_setting.
SETTING_APPLIED = "applied"
SETTING_REFUSED = "refused"
SETTING_UNREPORTED = "unreported"

# Seconds between a change made outside this channel and reading the list again.
SETTINGS_REFRESH_DELAY = 1.5

# When to read the list again after the channel opens or a setting turns grey:
# the TV announces the greying, but not always its end.
SETTINGS_RECHECK_DELAYS = (15, 60)

# What the model has, read once per run: name -> (request, key). A fixed list,
# for diagnostics and error texts. A key the firmware does not know also answers
# False or 0, and noise_reduction_support is False on a Frame 2024 that takes the
# setting: a False here is a hint, never a reason to hide an entity.
_FEATURE = "com.samsung/featureconf/"
QUICK_MEDIA_SWITCHING = "quick_media_switching"
MODEL_FLAGS = {
    "tv_year": ("get.system.info.int", _FEATURE + "product.tv_year"),
    "local_dimming": ("get.systemInfo.getValue.int", "56"),
    "micro_dimming_type": ("get.system.info.int", _FEATURE + "micro_dimming_type"),
    "peak_brightness": ("get.system.info.bool", _FEATURE + "product.peak_brightness"),
    "uhd_panel": ("get.system.info.bool", _FEATURE + "ud_panel_supported"),
    "hdr": ("get.system.info.bool", _FEATURE + "hdr_support"),
    "auto_hdr_remastering": (
        "get.system.info.bool",
        _FEATURE + "hdr.auto_remastering_support",
    ),
    "motion_plus": (
        "get.system.info.bool",
        _FEATURE + "product.motion_plus_supported",
    ),
    "led_clear_motion": (
        "get.system.info.bool",
        _FEATURE + "led_clear_motion_supported",
    ),
    QUICK_MEDIA_SWITCHING: (
        "get.system.info.bool",
        _FEATURE + "hdmi.quick_media_switching_support",
    ),
}


@dataclass(frozen=True)
class PictureModeLayer:
    """The picture modes the current input offers, as the TV lists them."""

    modes: tuple[tuple[str, str], ...]  # (setting id, localized label)
    current: str | None  # setting id of the current mode

    @property
    def labels(self) -> list[str]:
        return [label for _, label in self.modes]

    @property
    def current_label(self) -> str | None:
        for mode_id, label in self.modes:
            if mode_id == self.current:
                return label
        return None


def picture_mode_ocf(setting_id: str) -> str:
    """Return the pictureModeControl value for a quick-settings mode id.

    An HDR id (``MovieHdr``) gives the mode itself (``Movie``), like the
    getter's ``MovieHDR`` does in the select: one option per mode, and the
    suffix the TV reports at that moment is added when the mode is set (#400).
    Sent as listed, ``MovieHdr`` was refused with -32002 and the TV showed
    "This function isn't available", while ``MovieHDR`` was accepted.
    """
    base = setting_id
    suffix_len = len(_SETTING_ID_HDR_SUFFIX)
    if (
        len(setting_id) > suffix_len
        and setting_id[-suffix_len:].lower() == _SETTING_ID_HDR_SUFFIX
    ):
        base = setting_id[:-suffix_len]
    return _OCF_BY_SETTING_ID.get(base, base)


def parse_picture_mode_layer(layer: Any) -> PictureModeLayer | None:
    """Parse the picture-mode layer; None when it is not one or is unusable."""
    if not isinstance(layer, dict) or layer.get("id") != PICTURE_MODE_LAYER:
        return None
    prefix = f"{PICTURE_MODE_LAYER}@"
    modes: list[tuple[str, str]] = []
    for element in layer.get("elements") or ():
        if not isinstance(element, dict):
            continue
        element_id = element.get("id")
        if not isinstance(element_id, str) or not element_id.startswith(prefix):
            continue
        mode_id = element_id[len(prefix) :]
        label = element.get("subTitle")
        if not mode_id:
            continue
        if not isinstance(label, str) or not label.strip():
            label = mode_id
        modes.append((mode_id, label.strip()))
    if not modes:
        return None
    current = None
    try:
        index = int(layer.get("current_element_index"))
    except (TypeError, ValueError):
        index = -1
    if 0 <= index < len(modes):
        current = modes[index][0]
    return PictureModeLayer(tuple(modes), current)


def picture_mode_from_message(message: Any) -> PictureModeLayer | None:
    """Return the picture-mode layer carried by a channel message, if any.

    ``get.settings.data`` carries every layer as a list in ``response``;
    ``event.setting.update`` carries the changed ones in
    ``response.updateElement``. ``data`` may arrive as a JSON string.
    """
    data = _message_data(message)
    if data is None:
        return None
    response = data.get("response")
    if data.get("id") == "get.settings.data":
        layers = response
    elif data.get("id") == "event.setting.update" and isinstance(response, dict):
        layers = response.get("updateElement")
    else:
        return None
    if not isinstance(layers, list):
        return None
    for layer in layers:
        parsed = parse_picture_mode_layer(layer)
        if parsed is not None:
            return parsed
    return None


def parse_sound_output(layer: Any) -> str | None:
    """The name of the sound output in use; None when the layer is not it.

    Measured on a 2023 S90C (QE65S90C, 23_PTM_QD_T09) with a soundbar on
    HDMI-eARC: the sound output layer has one element, title "Sound Output",
    whose ``subTitle`` is the output in use, "Q-Series Soundbar(HDMI-eARC)",
    spelled exactly like the ``deviceName`` IP Control's
    ``externalSpeakerControl`` lists. The tiles under it (TV Speaker,
    Q-Symphony, Q-Series Soundbar(HDMI-eARC)) all carried
    ``is_selected: "false"``, so the ``subTitle`` is the only marker.
    """
    if not isinstance(layer, dict) or layer.get("id") != SOUND_OUTPUT_LAYER:
        return None
    # The layer has one element, and only the first is read.
    element = next(
        (e for e in layer.get("elements") or () if isinstance(e, dict)), None
    )
    if element is None:
        return None
    name = element.get("subTitle")
    if isinstance(name, str) and name.strip():
        return name.strip()
    return None


@dataclass(frozen=True)
class SettingElement:
    """One option of a quick setting, as the TV lists it."""

    element_id: str  # e.g. s/setting.layer.colortone@Warm1 (not always unique)
    title: str  # the setting's name in the menu language
    label: str  # the option's label shown in HA (usually the TV's subTitle)
    dim: bool  # greyed out on the TV's own menu
    # The subTitle the TV itself sent for this element, when that differs from
    # the label HA shows. set.settings.data is echo-based: every working write
    # sends the element's own fields back, so a label we synthesised for display
    # (a toggle's id suffix, #399) must not go on the wire (#404).
    wire_label: str | None = None

    @property
    def params(self) -> dict[str, str]:
        """What set.settings.data takes to select this option."""
        subtitle = self.label if self.wire_label is None else self.wire_label
        return {"id": self.element_id, "title": self.title, "subTitle": subtitle}


@dataclass(frozen=True)
class SettingLayer:
    """A quick setting: its options and the index of the current one."""

    layer_id: str
    elements: tuple[SettingElement, ...]
    current: int | None

    @property
    def greyed_out(self) -> bool:
        """True when no option can be chosen at the moment."""
        return all(element.dim for element in self.elements)

    @property
    def current_element(self) -> SettingElement | None:
        if self.current is None:
            return None
        return self.elements[self.current]


@dataclass(frozen=True)
class ExtSource:
    """An input the TV lists (TV, HDMI, DLNA), with the name it shows."""

    source_id: str  # e.g. s/source.layer.hdmi@HDMI3
    title: str  # e.g. CINEMA 60 - renamed by CEC once the receiver is on
    current: bool

    @property
    def short_id(self) -> str:
        """``HDMI3`` for ``s/source.layer.hdmi@HDMI3``."""
        short_id = self.source_id.rpartition("@")[2]
        port, _, suffix = short_id.partition("/")
        if port.startswith("HDMI") and suffix.isdecimal():
            return port
        return short_id


@dataclass(frozen=True)
class AppTile:
    """An app on the TV's home screen (get.apptiles)."""

    tile_id: str  # e.g. d/webapp@3201907018807, s/livetv@TVPLUS
    title: str
    icon_path: str | None = None  # a file on the TV, fetched with get.icon

    @property
    def app_id(self) -> str | None:
        """The Tizen app id of a web app tile (``3201907018807``), else None."""
        kind, _, app_id = self.tile_id.partition("@")
        return (app_id or None) if kind == "d/webapp" else None

    @property
    def input_id(self) -> str | None:
        """The input of a home-screen input tile (``HDMI1``), else None.

        A Frame 2023 (22_PONTUSM_FTV) lists its HDMI inputs as tiles,
        ``s/source.layer.hdmi@HDMI1/1`` or ``s/source.layer.hdmi@HDMI2``, the
        number after ``/`` present on some only, while get.extsources answers
        an empty list (#413).
        """
        kind, _, rest = self.tile_id.partition("@")
        if not kind.startswith("s/source.layer.") or not rest:
            return None
        return rest.partition("/")[0] or None


def parse_app_tiles(response: Any) -> tuple[AppTile, ...] | None:
    """Parse a get.apptiles response."""
    if not isinstance(response, list):
        return None
    tiles = []
    for item in response:
        if not isinstance(item, dict) or not isinstance(item.get("appId"), str):
            continue
        title = item.get("title")
        icon_path = item.get("iconPath")
        tiles.append(
            AppTile(
                item["appId"],
                title if isinstance(title, str) else item["appId"],
                icon_path if isinstance(icon_path, str) and icon_path else None,
            )
        )
    return tuple(tiles)


def apps_to_data(apps: tuple[AppTile, ...]) -> list[dict]:
    """Serialize app tiles for the on-disk cache (plain JSON-safe dicts)."""
    return [
        {"tile_id": a.tile_id, "title": a.title, "icon_path": a.icon_path} for a in apps
    ]


def apps_from_data(data: Any) -> tuple[AppTile, ...]:
    """Rebuild app tiles from the cache; tolerant of a missing/garbage file."""
    if not isinstance(data, list):
        return ()
    tiles = []
    for item in data:
        if isinstance(item, dict) and isinstance(item.get("tile_id"), str):
            title = item.get("title")
            icon = item.get("icon_path")
            tiles.append(
                AppTile(
                    item["tile_id"],
                    title if isinstance(title, str) else item["tile_id"],
                    icon if isinstance(icon, str) and icon else None,
                )
            )
    return tuple(tiles)


def _list_tiles(layer: dict) -> tuple[list[SettingElement], int | None] | None:
    """Options of a 2026-firmware "list preview" layer, with the current index.

    On ``26_RSM_FTV`` a list setting (picture mode, colour space, …) arrives as
    one ``SettingPreview`` element, and the real options sit two levels down:
    ``layer.child[0]`` is a ``Commonlayer`` (``type: Layer``, ``hasListInfo``),
    and ITS ``child[]`` are the option tiles (``type: SecondDepthOption``). Each
    tile is a one-element layer whose ``id`` carries the value after ``@`` and
    whose element holds the title, ``is_selected`` and ``dim`` (#399).
    """
    for child in layer.get("child") or ():
        if not isinstance(child, dict):
            continue
        inner = child.get("elements") or ()
        head = inner[0] if inner and isinstance(inner[0], dict) else None
        if head is None or str(head.get("hasListInfo")).lower() != "true":
            continue
        elements: list[SettingElement] = []
        current: int | None = None
        for tile in child.get("child") or ():
            if not isinstance(tile, dict) or not isinstance(tile.get("id"), str):
                continue
            opts = tile.get("elements") or ()
            opt = opts[0] if opts and isinstance(opts[0], dict) else {}
            title = opt.get("title")
            title = title.strip() if isinstance(title, str) else ""
            if str(opt.get("is_selected")).lower() == "true":
                current = len(elements)
            elements.append(
                SettingElement(
                    tile["id"],
                    title,
                    title,
                    str(opt.get("dim")).lower() == "true",
                )
            )
        if elements:
            return elements, current
    return None


def _toggle_elements(
    raw: list[dict],
) -> tuple[list[SettingElement], int | None] | None:
    """A broken toggle layer (``@Off``/``@On``), labelled by id suffix.

    Some 2026 toggles carry the *current* state as the ``subTitle`` of BOTH
    elements (``Off`` twice while off), with a constant ``current_element_
    index``, so the generic reader labels them the same and always picks the
    second (AI Mode, #399). The discriminator is a toggle whose two subtitles
    are identical: label each element by its id suffix and find the current one
    by matching that shared subtitle to a suffix. A toggle whose subtitles
    already differ (energy saving) is a normal two-option list — left to the
    generic reader, which this returns None for.
    """
    if len(raw) < 2 or not all(
        element.get("actionType") == "toggle" and "@" in element["id"]
        for element in raw
    ):
        return None
    subtitles = {
        element["subTitle"].strip()
        for element in raw
        if isinstance(element.get("subTitle"), str) and element["subTitle"].strip()
    }
    if len(subtitles) != 1:
        return None  # distinct subtitles are real labels; the generic reader fits
    state = next(iter(subtitles))
    elements: list[SettingElement] = []
    current: int | None = None
    for element in raw:
        suffix = element["id"].rpartition("@")[2]
        title = element.get("title")
        if suffix.strip().lower() == state.lower():
            current = len(elements)
        elements.append(
            SettingElement(
                element["id"],
                title if isinstance(title, str) else "",
                suffix,
                str(element.get("dim")).lower() == "true",
                # The suffix is the label HA shows; the TV is sent back the
                # subTitle it reported itself (#404).
                wire_label=state,
            )
        )
    return elements, current


def parse_setting_layer(layer: Any) -> SettingLayer | None:
    """Parse any quick-settings layer; None when it has no usable element."""
    if not isinstance(layer, dict) or not isinstance(layer.get("id"), str):
        return None
    listed = _list_tiles(layer)
    if listed is not None:
        elements, current = listed
        return SettingLayer(layer["id"], tuple(elements), current)
    raw = [
        element
        for element in (layer.get("elements") or ())
        if isinstance(element, dict) and isinstance(element.get("id"), str)
    ]
    toggled = _toggle_elements(raw)
    if toggled is not None:
        elements, current = toggled
        return SettingLayer(layer["id"], tuple(elements), current)
    elements = []
    for element in raw:
        label = element.get("subTitle")
        title = element.get("title")
        elements.append(
            SettingElement(
                element["id"],
                title if isinstance(title, str) else "",
                label.strip() if isinstance(label, str) else "",
                str(element.get("dim")).lower() == "true",
            )
        )
    if not elements:
        return None
    try:
        index = int(layer.get("current_element_index"))
    except (TypeError, ValueError):
        index = -1
    current = index if 0 <= index < len(elements) else None
    return SettingLayer(layer["id"], tuple(elements), current)


def parse_sources(response: Any) -> tuple[ExtSource, ...] | None:
    """Parse a get.extsources response."""
    if not isinstance(response, list):
        return None
    sources = []
    for item in response:
        if not isinstance(item, dict) or not isinstance(item.get("sourceId"), str):
            continue
        title = item.get("title")
        sources.append(
            ExtSource(
                item["sourceId"],
                title if isinstance(title, str) else item["sourceId"],
                str(item.get("currentSource")).lower() == "true",
            )
        )
    return tuple(sources)


def parse_ambient_light(response: Any) -> int | None:
    """Ambient-light level (LUXL) from a ``request.vconf.info.string`` answer.

    The answer nests the value: ``response -> response -> {key, value}``, where
    ``value`` is a JSON string of display registers. Returns the LUXL integer,
    or None when the field is absent or unparseable (another model, or a key
    that does not carry it).
    """
    if not isinstance(response, dict):
        return None
    inner = response.get("response")
    if not isinstance(inner, dict):
        return None
    raw = inner.get("value")
    if not isinstance(raw, str) or not raw:
        return None
    try:
        registers = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(registers, dict):
        return None
    try:
        return int(registers.get(_AMBIENT_LIGHT_FIELD))
    except (TypeError, ValueError):
        return None


def _message_data(message: Any) -> dict | None:
    """The inner ``data`` of a channel message (it may arrive as a string)."""
    if not isinstance(message, dict) or message.get("event") != EVENT:
        return None
    data = message.get("data")
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except ValueError:
            return None
    return data if isinstance(data, dict) else None


def _ssl_context() -> ssl.SSLContext:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


class SamsungMobileBFF:
    """Keep the quick-settings channel open while the TV is on.

    ``should_connect`` is asked before every connection attempt, so nothing
    is sent to a TV that is off. The quick settings and the input list are
    kept while connected and cleared when the connection drops, so callers
    never act on a list from before the TV went away.

    Writes were measured on a Frame 2024: ``set.settings.data`` (colour tone
    Standard -> Warm 1 -> Standard) and ``launch.extsource`` (TV -> HDMI3 ->
    TV) each answered ``status: ok`` within 0.7 s, and the TV pushed the new
    setting within a second. A write counts as applied only once the TV
    reports the new value, since ``ok`` alone was also answered for a sound
    mode the input no longer offered.
    """

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        name: str,
        should_connect: Callable[[], bool],
        initial_apps: tuple[AppTile, ...] = (),
        on_apps_changed: Callable[[tuple[AppTile, ...]], None] | None = None,
    ) -> None:
        self._session = session
        self._host = host
        self._name = base64.b64encode(name.encode()).decode()
        self._should_connect = should_connect
        self._listeners: list[Callable[[], None]] = []
        self._layer_listeners: list[Callable[[SettingLayer], None]] = []
        self._task: asyncio.Task | None = None
        self._background_tasks: set[asyncio.Task] = set()
        self._settings_refresh: asyncio.TimerHandle | None = None
        self._settings_rechecks: list[asyncio.TimerHandle] = []
        # What the model has (MODEL_FLAGS); kept once read, it cannot change.
        self.model_flags: dict[str, bool | int] = {}
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._seq = 0
        self._pending: dict[str, asyncio.Future] = {}
        self.picture_modes: PictureModeLayer | None = None
        self.layers: dict[str, SettingLayer] = {}
        # Name of the sound output in use (see parse_sound_output).
        self.sound_output: str | None = None
        self.sources: tuple[ExtSource, ...] = ()
        # Ambient-light level (LUXL) read from the display registers, or None
        # when the TV never reported it. A device-specific index, not lux.
        self.ambient_light: int | None = None
        # Seeded from the on-disk cache so the home-screen apps are a source
        # list the instant the entry loads, even with the TV in Art Mode or off
        # (the channel, hence a fresh get.apptiles, exists only in normal
        # viewing). A live read replaces them and fires on_apps_changed to save.
        self.apps: tuple[AppTile, ...] = tuple(initial_apps)
        self._on_apps_changed = on_apps_changed

    @property
    def connected(self) -> bool:
        return self._ws is not None and not self._ws.closed

    def add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Call ``listener`` whenever the settings or the inputs change."""
        self._listeners.append(listener)

        def remove() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return remove

    def add_layer_listener(
        self, listener: Callable[[SettingLayer], None]
    ) -> Callable[[], None]:
        """Call ``listener(layer)`` for each quick setting the TV reports."""
        self._layer_listeners.append(listener)

        def remove() -> None:
            if listener in self._layer_listeners:
                self._layer_listeners.remove(listener)

        return remove

    def start(self, create_task: Callable[..., asyncio.Task]) -> None:
        if self._task is None or self._task.done():
            self._task = create_task(self._run())

    async def stop(self) -> None:
        task, self._task = self._task, None
        if self._settings_refresh is not None:
            self._settings_refresh.cancel()
            self._settings_refresh = None
        self._cancel_rechecks()
        if self._ws is not None and not self._ws.closed:
            await self._ws.close()
        if task is not None:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        self._clear()

    def _notify(self) -> None:
        for listener in list(self._listeners):
            try:
                listener()
            except Exception:  # noqa: BLE001 - one listener must not stop others
                _LOGGER.debug("mobilebff listener raised", exc_info=True)

    def _set_picture_modes(self, layer: PictureModeLayer | None) -> None:
        if layer == self.picture_modes:
            return
        self.picture_modes = layer
        self._notify()

    def _clear(self) -> None:
        for future in self._pending.values():
            if not future.done():
                future.cancel()
        self._pending.clear()
        changed = bool(
            self.layers
            or self.sources
            or self.sound_output
            or self.ambient_light is not None
        )
        self.layers = {}
        self.sound_output = None
        self.sources = ()
        self.ambient_light = None
        # The app list is kept: it describes what is installed, not what is
        # on screen, and the media player builds its app sources from it once.
        if self.picture_modes is not None:
            self._set_picture_modes(None)
        elif changed:
            self._notify()

    def _apply_layers(self, layers: Any, replace: bool) -> None:
        if not isinstance(layers, list):
            return
        new = {} if replace else dict(self.layers)
        if replace:
            # A full read without a picture-mode layer means there is none now.
            self.picture_modes = None
        sound_output = None if replace else self.sound_output
        parsed_layers = []
        for raw in layers:
            parsed = parse_setting_layer(raw)
            if parsed is not None:
                new[parsed.layer_id] = parsed
                parsed_layers.append(parsed)
            picture = parse_picture_mode_layer(raw)
            if picture is not None:
                self.picture_modes = picture
            if isinstance(raw, dict) and raw.get("id") == SOUND_OUTPUT_LAYER:
                sound_output = parse_sound_output(raw)
        # The sound output's tiles do not change with the output in use, so
        # its name is compared on its own.
        changed = new != self.layers or sound_output != self.sound_output
        self.layers = new
        self.sound_output = sound_output
        for parsed in parsed_layers:
            for listener in list(self._layer_listeners):
                try:
                    listener(parsed)
                except Exception:  # noqa: BLE001
                    _LOGGER.debug("mobilebff layer listener raised", exc_info=True)
        if changed:
            self._notify()

    def _handle(self, message: Any) -> None:
        data = _message_data(message)
        if data is None:
            return
        kind = data.get("id")
        response = data.get("response")
        seq = data.get("seqId")
        if isinstance(seq, str) and seq in self._pending:
            future = self._pending.pop(seq)
            if not future.done():
                future.set_result(data)
        if kind == "get.settings.data":
            self._apply_layers(response, replace=True)
        elif kind == "event.setting.update" and isinstance(response, dict):
            before = self.layers
            self._apply_layers(response.get("updateElement"), replace=False)
            if any(
                layer.greyed_out and before[layer_id].greyed_out is False
                for layer_id, layer in self.layers.items()
                if layer_id in before
            ):
                self.schedule_settings_rechecks()
        elif kind == "get.extsources":
            sources = parse_sources(response)
            if sources is not None and sources != self.sources:
                self.sources = sources
                self._notify()
        elif kind == "get.apptiles":
            apps = parse_app_tiles(response)
            if apps and apps != self.apps:
                self.apps = apps
                if self._on_apps_changed is not None:
                    self._on_apps_changed(apps)
                self._notify()
        elif kind == VCONF_READ_STRING:
            # Initial answer and every pushed update (seqId "0") land here.
            lux = parse_ambient_light(response)
            if lux is not None and lux != self.ambient_light:
                self.ambient_light = lux
                self._notify()

    async def _run(self) -> None:
        delay = RETRY_MIN
        refusals = 0
        while True:
            if not self._should_connect():
                await asyncio.sleep(IDLE_CHECK)
                continue
            connected = False
            refused = False
            for port in (8002, 8001):
                try:
                    connected = await self._session_once(port)
                    refused = refused or not connected
                except asyncio.CancelledError:
                    raise
                except Exception as ex:  # noqa: BLE001
                    _LOGGER.debug(
                        "Quick-settings channel on %s:%s failed: %r",
                        self._host,
                        port,
                        ex,
                    )
                finally:
                    self._ws = None
                    self._clear()
                if connected:
                    break
            if connected:
                refusals = 0
            elif refused:
                refusals += 1
                if refusals >= MAX_REFUSALS:
                    _LOGGER.info(
                        "%s did not accept its quick-settings channel %d times: "
                        "picture modes will come from SmartThings or the fixed "
                        "list until the integration is reloaded",
                        self._host,
                        refusals,
                    )
                    return
            delay = RETRY_MIN if connected else min(delay * 2, RETRY_MAX)
            await asyncio.sleep(delay)

    async def _session_once(self, port: int) -> bool:
        """Run one connection until it closes; True if the TV accepted it."""
        scheme = "wss" if port == 8002 else "ws"
        url = (
            f"{scheme}://{self._host}:{port}/api/v2/channels/{CHANNEL}"
            f"?name={self._name}"
        )
        extra = {"ssl": _ssl_context()} if scheme == "wss" else {}
        ws = await asyncio.wait_for(
            self._session.ws_connect(url, heartbeat=20, **extra),
            timeout=CONNECT_TIMEOUT,
        )
        self._ws = ws
        retries: list[asyncio.Task] = []
        try:
            if not await self._wait_connected(ws):
                return False
            _LOGGER.debug("Quick-settings channel open on %s:%s", self._host, port)
            await self._send("get.settings.data")
            await self._send("get.extsources")
            await self._send("get.apptiles")
            self.schedule_settings_rechecks()
            # Read the display registers once; this also subscribes us to its
            # pushes, so the ambient-light level follows the room on its own.
            await self._send(VCONF_READ_STRING, {"key": POWER_VCONF_KEY})
            for ensure in (self._ensure_app_tiles, self._ensure_sources):
                task = asyncio.get_running_loop().create_task(ensure())
                retries.append(task)
                self._background_tasks.add(task)
                task.add_done_callback(self._background_tasks.discard)
            if not self.model_flags:
                flags = asyncio.get_running_loop().create_task(self._read_model_flags())
                self._background_tasks.add(flags)
                flags.add_done_callback(self._background_tasks.discard)
            async for msg in ws:
                if msg.type != aiohttp.WSMsgType.TEXT:
                    break
                try:
                    message = json.loads(msg.data)
                except ValueError:
                    continue
                self._handle(message)
            return True
        finally:
            for task in retries:
                task.cancel()
            if not ws.closed:
                await ws.close()

    async def _read_model_flags(self) -> None:
        """Ask what the model has; give up at the first request left unanswered."""
        found: dict[str, bool | int] = {}
        for name, (request, key) in MODEL_FLAGS.items():
            answer = await self._request(request, {"key": key})
            if answer is None:
                return
            response = answer.get("response")
            value = response.get("value") if isinstance(response, dict) else None
            if isinstance(value, (bool, int)):
                found[name] = value
        self.model_flags = found

    async def _ensure_app_tiles(self) -> None:
        """Ask for the home-screen apps again while the list is still empty."""
        for delay in APP_TILES_RETRY_DELAYS:
            await asyncio.sleep(delay)
            if self.apps or not self.connected:
                return
            _LOGGER.debug(
                "No app tiles from %s yet, asking again after %ss", self._host, delay
            )
            try:
                await self._send("get.apptiles")
            except (ConnectionError, aiohttp.ClientError, RuntimeError):
                return

    async def _ensure_sources(self) -> None:
        """Ask for the inputs again while the list is still empty."""
        for delay in SOURCES_RETRY_DELAYS:
            await asyncio.sleep(delay)
            if self.sources or not self.connected:
                return
            _LOGGER.debug(
                "No inputs from %s yet, asking again after %ss", self._host, delay
            )
            await self.async_refresh_sources()

    async def _wait_connected(self, ws: aiohttp.ClientWebSocketResponse) -> bool:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + CONNECT_TIMEOUT
        while (left := deadline - loop.time()) > 0:
            msg = await ws.receive(timeout=left)
            if msg.type != aiohttp.WSMsgType.TEXT:
                return False
            try:
                event = json.loads(msg.data).get("event")
            except (ValueError, AttributeError):
                continue
            if event == "ms.channel.connect":
                return True
            if event in ("ms.channel.unauthorized", "ms.channel.timeOut", "ms.error"):
                return False
        return False

    def _next_seq(self) -> str:
        self._seq += 1
        return str(self._seq)

    async def _send(
        self, request: str, params: dict | None = None, seq: str | None = None
    ) -> str:
        """Send a request; return its seqId (the TV echoes it in the answer)."""
        ws = self._ws
        if ws is None or ws.closed:
            raise ConnectionError("quick-settings channel is not open")
        seq = seq or self._next_seq()
        inner = {"version": "0.2", "id": request, "seqId": seq}
        inner["params"] = params or {}
        await ws.send_str(
            json.dumps(
                {
                    "method": "ms.channel.emit",
                    "params": {"event": EVENT, "to": "host", "data": json.dumps(inner)},
                }
            )
        )
        return seq

    async def _request(
        self, request: str, params: dict | None = None, timeout: float = 5
    ) -> dict | None:
        """Send and wait for the answer with the same seqId; None on timeout."""
        future = asyncio.get_running_loop().create_future()
        seq = self._next_seq()
        self._pending[seq] = future
        try:
            await self._send(request, params, seq)
            return await asyncio.wait_for(future, timeout)
        except (asyncio.TimeoutError, asyncio.CancelledError, ConnectionError):
            return None
        finally:
            self._pending.pop(seq, None)

    @staticmethod
    def _ok(answer: dict | None) -> bool:
        response = (answer or {}).get("response")
        return isinstance(response, dict) and response.get("status") == "ok"

    async def async_set_setting(
        self, layer_id: str, index: int, confirm_timeout: float = 4
    ) -> bool:
        """Select option ``index`` of a quick setting; True once the TV shows it."""
        result = await self.async_apply_setting(layer_id, index, confirm_timeout)
        return result == SETTING_APPLIED

    async def async_apply_setting(
        self, layer_id: str, index: int, confirm_timeout: float = 4
    ) -> str:
        """Select option ``index`` of a quick setting and say how it went.

        SETTING_APPLIED once the TV reports the new option, SETTING_REFUSED
        when it rejects the request (or there is no such option), and
        SETTING_UNREPORTED when it answers "ok" but reports nothing: a change
        that raises power use then waits for OK on the TV's screen (2026 Frame
        Pro AI Mode #404, S95D Game Mode #510).
        """
        layer = self.layers.get(layer_id)
        if layer is None or not 0 <= index < len(layer.elements):
            return SETTING_REFUSED
        if layer.current == index:
            return SETTING_APPLIED
        answer = await self._request("set.settings.data", layer.elements[index].params)
        if not self._ok(answer):
            _LOGGER.debug("Quick setting %s[%d] refused: %s", layer_id, index, answer)
            return SETTING_REFUSED
        loop = asyncio.get_running_loop()
        deadline = loop.time() + confirm_timeout
        while loop.time() < deadline:
            current = self.layers.get(layer_id)
            if current is not None and current.current == index:
                return SETTING_APPLIED
            await asyncio.sleep(0.1)
        _LOGGER.debug(
            "Quick setting %s[%d] answered ok but the TV did not report it",
            layer_id,
            index,
        )
        return SETTING_UNREPORTED

    def schedule_settings_refresh(self, delay: float = SETTINGS_REFRESH_DELAY) -> None:
        """Read every quick setting again shortly, once for a burst of calls.

        The TV pushes a change made with the remote or on this channel, but was
        seen to stay silent for one made over IP Control (Frame 2024).
        """
        if self._settings_refresh is not None:
            self._settings_refresh.cancel()
        self._settings_refresh = asyncio.get_running_loop().call_later(
            delay, self._start_settings_refresh
        )

    def schedule_settings_rechecks(self) -> None:
        """Read the list again a little later, in case a greyed setting is back.

        Seen after a restart on a Frame 2024: Picture size was pushed as greyed
        three seconds after the first read, and nothing was sent when it could
        be chosen again. A read never schedules another one, so a setting that
        stays grey costs two reads.
        """
        self._cancel_rechecks()
        loop = asyncio.get_running_loop()
        self._settings_rechecks = [
            loop.call_later(delay, self._start_settings_refresh)
            for delay in SETTINGS_RECHECK_DELAYS
        ]

    def _cancel_rechecks(self) -> None:
        for handle in self._settings_rechecks:
            handle.cancel()
        self._settings_rechecks = []

    def _start_settings_refresh(self) -> None:
        self._settings_refresh = None
        if not self.connected:
            return
        # _handle applies the answer; the task is kept referenced meanwhile.
        task = asyncio.get_running_loop().create_task(
            self._request("get.settings.data")
        )
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)

    async def async_launch_source(self, source_id: str) -> bool:
        """Switch to an input; True when the TV accepted it."""
        answer = await self._request("launch.extsource", {"requestId": source_id})
        if not self._ok(answer):
            _LOGGER.debug("Input %s refused: %s", source_id, answer)
            return False
        # The input list has no change broadcast: read it again once the TV
        # has had time to switch (it showed the new input within 12 s).
        asyncio.get_running_loop().call_later(3, self._schedule_source_refresh)
        return True

    def _schedule_source_refresh(self) -> None:
        """Start the delayed input re-read, keeping a reference to the task.

        The event loop holds only a weak reference to tasks; one started with
        a bare ensure_future and never stored can be garbage-collected before
        it finishes.
        """
        task = asyncio.get_running_loop().create_task(self.async_refresh_sources())
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)

    async def async_launch_app(self, tile_id: str) -> bool:
        """Open an app tile; True when the TV accepted it."""
        answer = await self._request("launch.app", {"requestId": tile_id})
        if not self._ok(answer):
            _LOGGER.debug("App tile %s refused: %s", tile_id, answer)
            return False
        return True

    async def async_get_icon(self, icon_path: str) -> bytes | None:
        """The image file at ``icon_path`` on the TV, or None.

        get.icon takes the file path in ``requestId`` (a tile or Tizen id
        returned an empty ``base64``) and answers it in base64: the
        SmartThings tile's 152x152 PNG came back as 15 kB on a Frame 2024.
        """
        answer = await self._request("get.icon", {"requestId": icon_path})
        response = (answer or {}).get("response")
        encoded = response.get("base64") if isinstance(response, dict) else None
        if not isinstance(encoded, str) or not encoded:
            return None
        try:
            return base64.b64decode(encoded, validate=False)
        except (ValueError, TypeError):
            return None

    def find_source_tile(self, *names: str) -> AppTile | None:
        """The input tile whose input (``HDMI1``) or title matches one of names.

        The fallback when get.extsources has no match: launch.app on the tile
        switched a Frame 2023 to that input at once (#413). Only input tiles
        are considered, so an app tile titled like a source is never opened.
        """
        wanted = [n.casefold() for n in names if n]
        tiles = [tile for tile in self.apps if tile.input_id]
        for tile in tiles:
            if tile.input_id.casefold() in wanted:
                return tile
        for tile in tiles:
            if tile.title.casefold() in wanted:
                return tile
        return None

    def find_app(self, app_id: str) -> AppTile | None:
        """The home-screen tile of a Tizen app id."""
        for tile in self.apps:
            if tile.app_id == app_id:
                return tile
        return None

    async def async_refresh_sources(self) -> None:
        """Request a fresh input list; changes arrive on the channel."""
        try:
            await self._send("get.extsources")
        except (ConnectionError, aiohttp.ClientError, RuntimeError):
            pass

    def hdmi_inputs(self) -> tuple[tuple[str, str], ...]:
        """The HDMI inputs the TV lists, as (title, short id): ("PC", "HDMI2")."""
        return tuple(
            (source.title, source.short_id)
            for source in self.sources
            if _HDMI_SHORT_ID.match(source.short_id)
        )

    async def async_read_settings(self) -> bool:
        """Read the quick settings again; True once the TV has answered.

        The answer is applied (and the listeners told of a change) before this
        returns. For a setting the TV may not push when it changes: the sound
        output's push is not measured on the S90C (QE65S90C, 23_PTM_QD_T09).
        """
        return await self._request("get.settings.data") is not None

    def find_source(self, *names: str) -> ExtSource | None:
        """The input whose short id (``HDMI3``) or title matches one of names."""
        wanted = [n.casefold() for n in names if n]
        for source in self.sources:
            if source.short_id.casefold() in wanted:
                return source
        for source in self.sources:
            if source.title.casefold() in wanted:
                return source
        return None
