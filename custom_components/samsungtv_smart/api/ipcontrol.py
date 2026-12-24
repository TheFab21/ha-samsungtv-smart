"""Samsung IP Control (JSON-RPC) client.

Talks to recent Samsung TVs over the undocumented JSON-RPC interface on
HTTPS port 1516. This is used as a reliable, SmartThings-free power path on
Frame TVs: the WebSocket KEY_POWER command only toggles between normal viewing
and Art Mode, whereas `powerControl` issues an explicit hardware on/off that
works from any state (including Art Mode).

Protocol notes (confirmed on Frame 2024 / 2025):
  * HTTPS POST to https://<ip>:1516/ with a self-signed certificate (no verify).
  * Only Accept + Content-Type headers are sent.
  * Two-step auth: `createAccessToken` returns a token after the user accepts an
    on-screen prompt; the token is then passed in `params.AccessToken` on every
    later call. The token persists across power cycles (pair once).
  * Pairing only works while the TV is OUT of Art Mode; in Art Mode the endpoint
    does not respond and the request times out.
  * The TV must have "IP Remote" enabled
    (Settings -> Connections -> Network -> Expert Settings).
  * Older Samsung TVs (Tizen <= 5.5, ~2020 Frames) negotiate a weak DH group
    that OpenSSL's default security level rejects ("dh key too small"). The
    client detects this and transparently retries with @SECLEVEL=0.

The blocking HTTP work runs in the executor so the event loop is never blocked.
The SSL context is also built lazily inside the executor — `create_default_context`
loads CA certs from disk, which would block the event loop if done at __init__.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from copy import deepcopy
from enum import StrEnum
from hashlib import sha256
import http.client
import json
import logging
import re
import ssl
import time
from typing import Any

from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

# The TV's JSON-RPC server on port 1516 handles one connection at a time and
# resets ("Connection reset by peer" / TLS handshake failure) any that overlap.
# Every entity builds its own SamsungIPControl instance, so serialize all calls
# to a given host through a shared per-host lock — otherwise the media_player
# art poll, the state coordinators, the backlight/picture number sliders and
# the color-tone select trample each other. Keyed by host so multiple TVs stay
# independent. Created lazily on the running loop.
_HOST_LOCKS: dict[str, _HostGate] = {}

# Per-endpoint circuit breaker for background reads (#409). The gate above
# serializes every call to a TV, so when the TV stops answering without
# refusing — a set shutting down still accepts the TCP connection but never
# completes the TLS handshake or the reply — every call queued behind the first
# one spends its own CMD_TIMEOUT. Measured on a 2018 UE82NU8005 going into
# standby: a speaker read, an Art Mode read and a volume read timed out one
# after another and the media player update took 11 s, every 30 s for four
# minutes. So a failure that cost time marks the endpoint unreachable for a
# short while, and the background reads that follow fail at once instead of
# timing out in turn. Writes, pairing and user-initiated calls
# (priority_requests) always go to the wire, and any answer at all clears the
# mark. A refused connection costs nothing and leaves the breaker alone, so a
# TV that is merely off does not delay its own wake-up.
_UNREACHABLE_UNTIL: dict[tuple[str, int], float] = {}
# Seconds a failed call must have taken to open the breaker.
_SLOW_FAILURE = 1.0
# Seconds background reads are short-circuited after such a failure.
_UNREACHABLE_BACKOFF = 10.0

# Set for the duration of a user-initiated operation (see priority_requests).
# Every IP Control call made inside it jumps ahead of the background polls
# queued on the host gate. A ContextVar rather than an argument because the
# operation spans several calls across two modules — a write is typically a
# panel check, the write itself and a panel read-back — and all of them have
# to overtake the queue for the sequence to fit in its caller's budget.
_PRIORITY_REQUEST: ContextVar[bool] = ContextVar(
    "samsungtv_ip_priority_request", default=False
)

# Share only authenticated getters without parameters or side effects.
_SHAREABLE_READ_METHODS = frozenset(
    {
        "powerControl",
        "getTVStates",
        "getVideoStates",
        "pictureModeControl",
        "speakerSelectControl",
        "muteControl",
        "directVolumeControl",
        "externalSpeakerControl",
        "directChannelControl",
        "colorToneControl",
    }
)


@contextmanager
def priority_requests() -> Iterator[None]:
    """Mark everything done in this block as user-initiated.

    Background polls stand aside for it on the host gate. Use it for an action
    the user is waiting on — never for a periodic refresh, which would defeat
    the point.
    """
    token = _PRIORITY_REQUEST.set(True)
    try:
        yield
    finally:
        _PRIORITY_REQUEST.reset(token)


class _SharedRead:
    def __init__(self) -> None:
        self.task: asyncio.Task[dict[str, Any]] | None = None
        self.started = False
        self.waiters = 0
        self.shared = False


class _ReadContextChanged(Exception):
    """Retry after the token or endpoint changes while a read is queued."""


class _HostGate:
    """Serializes calls to one TV, letting user-initiated ones go first.

    A plain lock is FIFO, so a write landed behind every poll already queued
    and waited for all of them. Measured on a 2022 Frame woken by an external
    IR blaster (#319): the coordinators' own refreshes took 14.5 s, 28 s and
    36 s while the Art Mode switch allows each attempt 10 s, so all three
    attempts expired inside the pre-write panel read and the write was never
    issued.

    So waiters are not a queue but a two-class priority queue, FIFO within a
    class. A priority caller waits only for the request already on the wire —
    bounded by CMD_TIMEOUT — however deep the backlog behind it. Writes are
    user-initiated and rare, so the polls they overtake lose a tick, not their
    turn; nothing here waits on a background caller, so a write cannot be
    deadlocked by one.
    """

    def __init__(self) -> None:
        self._busy = False
        # (class, arrival, waiter): class 0 is user-initiated, 1 background.
        self._waiters: list[tuple[int, int, asyncio.Future]] = []
        self._arrivals = 0
        self._read_generation = 0
        self._shared_reads: dict[tuple, _SharedRead] = {}

    async def share_queued_read(
        self,
        key: tuple,
        request: Callable[[_SharedRead], Awaitable[dict[str, Any]]],
    ) -> dict[str, Any]:
        """Share queued reads; a read that has started cannot be reused."""
        flight = self._shared_reads.get(key)
        task = flight.task if flight is not None else None
        if flight is None or task is None or flight.started or task.done():
            flight = _SharedRead()
            task = asyncio.create_task(request(flight))
            flight.task = task
            self._shared_reads[key] = flight

            def finished(task: asyncio.Task) -> None:
                if self._shared_reads.get(key) is flight:
                    self._shared_reads.pop(key)
                # Consume errors when every waiter has cancelled.
                if not task.cancelled():
                    task.exception()

            task.add_done_callback(finished)
        else:
            flight.shared = True

        flight.waiters += 1
        try:
            # One cancelled waiter must not cancel the shared read.
            result = await asyncio.shield(task)
            return deepcopy(result) if flight.shared else result
        finally:
            flight.waiters -= 1
            if not flight.waiters and not flight.started and not task.done():
                if self._shared_reads.get(key) is flight:
                    self._shared_reads.pop(key)
                task.cancel()

    @asynccontextmanager
    async def acquire(self, *, priority: bool = False) -> AsyncIterator[None]:
        """Hold the host's single request slot."""
        if self._busy:
            self._arrivals += 1
            waiter = asyncio.get_running_loop().create_future()
            entry = (0 if priority else 1, self._arrivals, waiter)
            self._waiters.append(entry)
            try:
                await waiter
            except asyncio.CancelledError:
                if entry in self._waiters:
                    self._waiters.remove(entry)
                elif waiter.done() and not waiter.cancelled():
                    # The slot was handed over and then we were cancelled:
                    # pass it on rather than stranding it.
                    self._wake_next()
                raise
        else:
            self._busy = True
        try:
            yield
        finally:
            self._wake_next()

    def _wake_next(self) -> None:
        """Hand the slot to the best waiter, or mark it free."""
        while self._waiters:
            self._waiters.sort(key=lambda entry: entry[:2])
            waiter = self._waiters.pop(0)[2]
            if not waiter.done():
                waiter.set_result(None)
                return
        self._busy = False


def _host_lock(host: str) -> _HostGate:
    """Return the shared serialization gate for one TV host."""
    lock = _HOST_LOCKS.get(host)
    if lock is None:
        lock = _HostGate()
        _HOST_LOCKS[host] = lock
    return lock


DEFAULT_IP_CONTROL_PORT = 1516
JSONRPC_VERSION = "2.0"
COLOR_TONE_OPTIONS = ("Cool", "Standard", "Warm1", "Warm2")
# pictureModeControl values offered by default: the TV's OCF names, the same
# in every menu language (the French menu shows "Cinéma" for "Movie"). Both a
# Frame 2024 (QE55LS03D) and a 2026 QD-OLED (TQ65S95H) accepted exactly these
# and refused Natural, Entertainment, Relax, Intelligent and CAL-DAY/NIGHT with
# -32002. A mode the TV reports that is not listed here is learned by the
# select; the full predefined set is picture_mode_keys.IP_PICTURE_MODES.
PICTURE_MODE_OPTIONS = ("Dynamic", "Standard", "Movie", "FilmmakerMode", "Eco")
# speakerSelectControl public values (verified on Frame 2024/2025). "External"
# is REPORTED by the getter when an external device (e.g. HDMI-eARC receiver)
# is active, but SELECTING a specific external device goes through
# externalSpeakerControl with the device's name/id from its getter.
SPEAKER_SELECT_OPTIONS = ("Internal", "External", "AudioOut/Optical")
# Key under which _sync_request wraps JSON-array results (e.g. the external
# speaker list) to keep its dict return contract.
LIST_RESULT_KEY = "_list_result"

CMD_TIMEOUT = 5  # seconds for normal commands
# How long an accepted powerOff gets to show up before a caller falls back to
# another power-off path (#461). A 2023 32" Frame (QN32LS03C) took ~2.3 s to
# reach standby: go_to_standby and REST PowerState=standby came 0.8-1 s after
# the old 0.5 s window had closed, and the KEY_POWER fallback, sent into that
# transition, woke the TV back up in 3 power-offs out of 4.
POWER_OFF_CONFIRM_WINDOW = 5.0
POWER_OFF_POLL_INTERVAL = 0.5
# A TV entering standby may stop answering: keep each read-back short so one
# unanswered read does not stretch the window by a full CMD_TIMEOUT.
POWER_OFF_POLL_TIMEOUT = 2
PAIR_TIMEOUT = 30  # seconds: pairing waits for the on-screen acceptance


def resolve_speaker_select_option(value: str, external_devices: dict[str, str]) -> str:
    """Return the public option name for a speaker output value.

    Some Q-Symphony firmware reports the external speaker's device ID in
    ``getTVStates.speakerSelect`` instead of a public target name. Resolve that
    ID to the device name published by ``externalSpeakerControl`` and normalize
    the standard target names reported with inconsistent capitalization.
    """
    for name, device_id in external_devices.items():
        if value == device_id:
            return name

    public_options = {option.casefold(): option for option in SPEAKER_SELECT_OPTIONS}
    return public_options.get(value.casefold(), value)


# JSON-RPC error code returned when the access token is missing/expired.
ERROR_UNAUTHORIZED = -32010
# JSON-RPC "Parse error". Our requests are always well-formed JSON, and the 32"
# and other calls succeed, so in practice this firmware returns -32700 when the
# AccessToken is stale/unrecognized: a fresh pairing always clears it. Treated
# as an auth error (re-pair required) when a token was actually sent.
ERROR_PARSE_STALE_TOKEN = -32700
# Generic "Server error". Observed for expert-picture controls (e.g.
# colorToneControl) when the TV's current picture mode does not allow the
# setting to be changed — Dynamic/HDR-dynamic modes drive color tone
# automatically and reject manual writes, while Standard/Movie/Filmmaker
# accept them. Not a transport or pairing problem: retrying after switching
# picture mode succeeds.
ERROR_SERVER = -32002
# The TV's server-error family, decoded from the live mde IP Control library
# (T-PTMDDEUC / Tizen 9 — see notes/T-PTMDDEUC/IPCONTROL_LIVE.md). They all
# carry message "Server error"; the data string is the real reason:
#   -32000 "Unknown"            -32001 "Not supported model"
#   -32002 "Failed"             -32003 "Invalid operation"
#   -32004 "No support for batch request"
# -32001 is a permanent model-capability verdict (latch it). -32000/-32002/
# -32003 are state-dependent — an expert-picture write in a mode that drives
# it automatically, or a volume read while audio is on an external speaker
# output (directVolumeControl answers -32003 there) — so they are retryable
# once the state changes, not a missing capability.
ERROR_UNKNOWN = -32000
ERROR_NOT_SUPPORTED_MODEL = -32001
ERROR_INVALID_OPERATION = -32003
ERROR_NO_BATCH = -32004
# The server-error codes that mean "refused in the current state"; handled
# like a mode lock (retry once the state changes), unlike -32001.
SERVER_STATE_CODES = frozenset({ERROR_UNKNOWN, ERROR_SERVER, ERROR_INVALID_OPERATION})
# Methods whose server-state error genuinely means "the current picture mode
# forbids this write". Reads (notably getTVStates) return the same family for
# unrelated reasons, so the picture-mode advice must not be attached to them.
PICTURE_WRITE_METHODS = frozenset(
    {
        "AMP.blurReductionControl",
        "AMP.judderReductionControl",
        "AMP.LEDClearMotionControl",
        "applyPictureSettingsControl",
        "autoHDRRemasteringControl",
        "autoMotionPlusControl",
        "brightnessOptimizationControl",
        "contrastEnhancerControl",
        "digitalCleanViewControl",
        "gamma.BT1886Control",
        "HDRToneMappingControl",
        "localDimmingControl",
        "motionLightingControl",
        "peakBrightnessControl",
        "backlightControl",
        "brightnessControl",
        "colorControl",
        "colorSpaceControl",
        "colorToneControl",
        "contrastControl",
        "sharpnessControl",
        "tintControl",
    }
)
# JSON-RPC "Method not found". AMBIGUOUS on Frames: the SAME code is returned
# both when a method genuinely doesn't exist on the model AND when it exists but
# isn't available in the current TV state — notably the picture controls while
# the panel is in Art Mode (calibration applies to normal viewing only). So it
# must be treated as "not available right now", NOT latched as permanently
# unsupported.
ERROR_METHOD_NOT_FOUND = -32601

# Art-mode desync guard: number of consecutive reads where the artModeControl
# flag claims "on" while getTVStates.pictureMode shows a real (non-art) picture
# mode before we stop trusting the flag and treat the panel as authoritative.
# 1 disagreement is just a transition lag (pictureMode flips ~one sample before
# the flag on exit); a persistent one means the flag has wedged "on".
ART_DESYNC_THRESHOLD = 2

# getTVStates.pictureMode ids the TV generates instead of a named mode (the
# home screen, apps, AI Customisation). Same pattern as picture_mode_keys.py,
# repeated here so this module keeps importing on its own.
_GENERATED_PICTURE_MODE = re.compile(r"^Gen_\d+")


class SamsungIPControlError(Exception):
    """Base error for IP Control communication failures."""

    # The JSON-RPC error code, where the caller has to tell two codes of the
    # same exception class apart (-32601 and -32001 are both "unsupported").
    code: int | None = None


class SamsungIPControlAuthError(SamsungIPControlError):
    """The access token is missing, invalid or expired — re-pairing is required."""


class SamsungIPControlModeLockedError(SamsungIPControlError):
    """The control is rejected by the TV's current picture mode (code -32002).

    Not a transport, pairing, or capability problem — the same request
    succeeds once the TV is switched to a picture mode that allows manual
    writes (e.g. Standard/Movie/Filmmaker rather than Dynamic/HDR-dynamic).
    """


class SamsungIPControlUnsupportedError(SamsungIPControlError):
    """The method is not available (code -32601) — "Method not found".

    AMBIGUOUS: the TV returns the same code whether the method genuinely does
    not exist on this model OR it exists but is unavailable in the current state
    (e.g. the picture controls while the panel is in Art Mode). Treat it as
    "not available right now" — surface a clear message but do NOT latch it as
    permanently unsupported, since it may succeed once the TV leaves Art Mode.
    """


class SamsungIPControlTransportError(SamsungIPControlError):
    """Network-layer failure reaching the TV (timeout, host unreachable, etc).

    Distinct from an application-level error: on many Frames (notably the
    2020/2021 sets) the TV drops off the network entirely when powered off,
    so a transport failure on the IP Control port is indistinguishable from
    "the TV is simply off" and should not be treated as a hard error.
    """


class SamsungIPControl:
    """Minimal async client for the Samsung IP Control JSON-RPC interface."""

    def __init__(
        self,
        hass: HomeAssistant,
        host: str,
        *,
        port: int = DEFAULT_IP_CONTROL_PORT,
        token: str | None = None,
    ) -> None:
        """Initialize the client."""
        self._hass = hass
        self._host = host
        self._port = port
        self._token = token
        # SSL context is built lazily inside the executor (see _build_ssl_context).
        # `ssl.create_default_context()` loads CA certificates from disk, which
        # blocks the event loop — HA raises a warning if that happens here.
        self._ctx: ssl.SSLContext | None = None
        # Older TVs (Tizen <= 5.5, ~2020 Frames) negotiate a weak DH group and
        # are rejected by OpenSSL's default security level. When that happens
        # we retry once with @SECLEVEL=0 and remember it for subsequent calls.
        self._tls_legacy = False
        # Consecutive (artModeControl says on / pictureMode says not-art)
        # disagreements, for the desync guard in async_get_art_mode.
        self._art_desync_count = 0

    @property
    def port(self) -> int:
        """Return the port this client talks to (1516, or 1515 on pre-2020 TVs)."""
        return self._port

    @property
    def token(self) -> str | None:
        """Return the current access token, if any."""
        return self._token

    def set_token(self, token: str | None) -> None:
        """Update the stored access token."""
        self._token = token

    # -- public API ----------------------------------------------------------

    async def async_pair(self) -> str:
        """Create and store an access token. TV must be OUT of Art Mode."""
        result = await self._async_request(
            "createAccessToken", include_token=False, timeout=PAIR_TIMEOUT
        )
        token = result.get("AccessToken")
        if not token or not isinstance(token, str):
            raise SamsungIPControlError(f"no AccessToken in response: {result!r}")
        self._token = token
        return token

    async def async_get_power_state(self, *, timeout: int = CMD_TIMEOUT) -> str:
        """Return 'powerOn' or 'powerOff'. A TV in Art Mode reports 'powerOn'."""
        result = await self._async_request("powerControl", timeout=timeout)
        return result.get("power", "unknown")

    async def async_power_on(self) -> str:
        """Power the TV on (returns into its last state, e.g. Art Mode)."""
        result = await self._async_request("powerControl", {"power": "powerOn"})
        return result.get("power", "unknown")

    async def async_power_off(self) -> str:
        """Power the TV off (works from Art Mode)."""
        result = await self._async_request("powerControl", {"power": "powerOff"})
        return result.get("power", "unknown")

    async def async_reboot(self) -> str:
        """Reboot the TV.

        Uses the same ``powerControl`` method as power on/off, with the
        ``reboot`` argument (confirmed empirically on Frame 2024/2025). The
        access token survives the reboot, so no re-pairing is needed afterwards.
        Issued over the JSON-RPC channel (port 1516), which is independent of
        the WebSocket channels — so it still lands when the Art WebSocket has
        gone unresponsive ("zombie"), making it a recovery path for that case.
        """
        result = await self._async_request("powerControl", {"power": "reboot"})
        return result.get("power", "unknown")

    async def async_get_art_mode(
        self, *, power_state: str | None = None
    ) -> bool | None:
        """Return whether the TV is currently displaying Art Mode.

        Returns ``True`` if art is on the panel, ``False`` for normal viewing
        or a powered-off TV, and ``None`` if the state can't be determined.
        Raises on transport/auth errors.

        ``artModeControl`` (no parameter) is the semantic getter and the
        primary source. It is cross-checked against ``getTVStates.pictureMode``
        — which is ``"Ambient"`` only while art is on the panel — to catch the
        firmware fault we hit once: the artModeControl flag can wedge ``on``
        while a real input is displayed. A single disagreement is just a
        transition lag (pictureMode flips ~one sample before the flag when
        leaving art), so only a disagreement persisting for
        ``ART_DESYNC_THRESHOLD`` consecutive reads makes us treat the panel
        (pictureMode) as authoritative and return ``False``.

        PowerState is checked first and wins: a powered-off TV is never showing
        art (and pictureMode would be a stale ``"Ambient"``), so ``powerOff``
        short-circuits to ``False``. Art Mode itself reports ``powerOn``.
        ``power_state`` is a powerControl answer the caller has just read, to
        save asking again.

        A generated ``Gen_<n>`` pictureMode is not counted as a disagreement
        before ``pictureModeControl`` has been asked: see
        :meth:`async_generated_mode_is_art`.
        """
        if power_state is None:
            power_state = await self.async_get_power_state()
        if power_state == "powerOff":
            self._art_desync_count = 0
            return False

        art_result = await self._async_request("artModeControl")
        art_flag = art_result.get("artMode")

        # Independent panel read for the cross-check.
        try:
            states = await self._async_request("getTVStates")
            picture_mode = states.get("pictureMode")
        except SamsungIPControlError:
            picture_mode = None
        panel_art = picture_mode == "Ambient" if picture_mode is not None else None

        if art_flag not in ("artModeOn", "artModeOff"):
            # Unexpected flag value — fall back to the panel signal if we have
            # one, otherwise unknown.
            self._art_desync_count = 0
            return panel_art

        flag_on = art_flag == "artModeOn"

        if flag_on and panel_art is False:
            settled = await self.async_generated_mode_is_art(
                picture_mode, art_flag=art_flag
            )
            if settled is True:
                # The flag is right and the getTVStates snapshot is stale
                # (#447): not a desync, so it must not count as one.
                self._art_desync_count = 0
                return True
            # Flag says art, panel says a real input. Tolerate a brief lag;
            # escalate to the panel only once it persists.
            self._art_desync_count += 1
            if self._art_desync_count >= ART_DESYNC_THRESHOLD:
                _LOGGER.debug(
                    "IP Control art-mode: artModeControl wedged 'on' but "
                    "pictureMode='%s' (not art) for %d reads — trusting panel, "
                    "art mode off",
                    picture_mode,
                    self._art_desync_count,
                )
                return False
            return True

        self._art_desync_count = 0
        return flag_on

    async def async_generated_mode_is_art(
        self, picture_mode: Any, *, art_flag: str | None = None
    ) -> bool | None:
        """Settle a ``Gen_<n>`` pictureMode read while the art flag is on.

        getTVStates.pictureMode can stay on a generated id (``Gen_327705``,
        the home screen code) after the Frame has gone back to art, while
        ``artModeControl`` correctly says ``artModeOn`` (#447, QE43LS03FAUXXH).
        ``pictureModeControl`` tells the two cases apart. It sits in the
        none-ambient dispatch map, so with art on the panel it answers
        ``-32601`` (or ``"Ambient"``, seen for minutes after a wake from
        standby into art), and on the real home screen or in an app it
        answers the same ``Gen_<n>`` id as getTVStates.

        Returns ``True`` when art is on the panel, ``False`` when
        ``pictureModeControl`` reports a real mode, and ``None`` when there is
        nothing to settle or no answer to settle it on: ``picture_mode`` is
        not a generated id, the flag is not ``artModeOn``, or the request
        failed some other way. ``None`` leaves the caller on its usual path.

        ``art_flag`` is an artModeControl answer the caller has just read, to
        save asking again. Any error reading the flag here gives ``None``: a
        ``-32601`` from artModeControl means the TV has no art-mode getter.
        The ``-32601`` that settles the case comes from pictureModeControl and
        describes what is on screen, not the model, so nothing is recorded as
        unsupported.
        """
        if not isinstance(picture_mode, str):
            return None
        if not _GENERATED_PICTURE_MODE.match(picture_mode):
            return None
        if art_flag is None:
            # Its own try: a -32601 from artModeControl means the TV has no
            # art-mode getter (non-Frames, some Frames), not art on the panel.
            # Only pictureModeControl's -32601 says that.
            try:
                result = await self._async_request("artModeControl")
            except SamsungIPControlError:
                return None
            art_flag = result.get("artMode")
        if art_flag != "artModeOn":
            return None
        try:
            result = await self._async_request("pictureModeControl")
        except SamsungIPControlUnsupportedError as ex:
            if ex.code != ERROR_METHOD_NOT_FOUND:
                return None
            _LOGGER.debug(
                "IP Control art-mode: getTVStates pictureMode='%s' but the flag "
                "is on and pictureModeControl is refused — art is on the panel",
                picture_mode,
            )
            return True
        except SamsungIPControlError:
            return None
        value = result.get("pictureMode")
        if not isinstance(value, str) or not value.strip():
            return None
        return value.strip() == "Ambient"

    async def async_set_art_mode_on(self) -> None:
        """Switch the TV to Art Mode."""
        await self._async_request("artModeControl", {"artMode": "artModeOn"})

    async def async_set_art_mode_off(self) -> None:
        """Switch the TV out of Art Mode, back to normal viewing.

        Combined with :meth:`async_power_on`, this gives a deterministic path
        to normal viewing: ``power_on`` lands the TV in Art Mode, then
        ``set_art_mode_off`` exits to live content.
        """
        await self._async_request("artModeControl", {"artMode": "artModeOff"})

    async def async_get_backlight(self) -> int:
        """Return the current picture backlight value."""
        result = await self._async_request("backlightControl")
        value = result.get("backlight")
        if value is None:
            raise SamsungIPControlError(f"no backlight in response: {result!r}")
        try:
            return int(value)
        except (TypeError, ValueError) as ex:
            raise SamsungIPControlError(
                f"invalid backlight response: {result!r}"
            ) from ex

    async def async_set_backlight(self, value: int) -> int:
        """Set and return the picture backlight value."""
        backlight = int(value)
        if backlight < 0 or backlight > 50:
            raise SamsungIPControlError("backlight must be between 0 and 50")
        result = await self._async_request("backlightControl", {"backlight": backlight})
        response_value = result.get("backlight", backlight)
        try:
            return int(response_value)
        except (TypeError, ValueError) as ex:
            raise SamsungIPControlError(
                f"invalid backlight response: {result!r}"
            ) from ex

    async def async_get_setting(self, method: str, param: str) -> Any:
        """Read one ``<x>Control`` value (getter: the method with no params)."""
        result = await self._async_request(method)
        if param not in result:
            raise SamsungIPControlError(f"no {param} in {method} response: {result!r}")
        return result[param]

    async def async_set_setting(self, method: str, param: str, value: Any) -> Any:
        """Write one ``<x>Control`` value and return what the TV echoes."""
        result = await self._async_request(method, {param: value})
        return result.get(param, value)

    async def async_get_color_tone(self) -> str:
        """Return the current picture color tone."""
        result = await self._async_request("colorToneControl")
        value = result.get("colorTone")
        if not isinstance(value, str):
            raise SamsungIPControlError(f"no colorTone in response: {result!r}")
        if value not in COLOR_TONE_OPTIONS:
            raise SamsungIPControlError(f"unexpected colorTone response: {result!r}")
        return value

    async def async_set_color_tone(self, value: str) -> str:
        """Set and return the picture color tone."""
        if value not in COLOR_TONE_OPTIONS:
            raise SamsungIPControlError(
                f"colorTone must be one of {', '.join(COLOR_TONE_OPTIONS)}"
            )
        result = await self._async_request("colorToneControl", {"colorTone": value})
        response_value = result.get("colorTone", value)
        if not isinstance(response_value, str):
            raise SamsungIPControlError(f"invalid colorTone response: {result!r}")
        if response_value not in COLOR_TONE_OPTIONS:
            raise SamsungIPControlError(f"unexpected colorTone response: {result!r}")
        return response_value

    async def async_set_video_setting(self, method: str, field: str, value: int) -> int:
        """Set one expert picture setting and return the echoed value.

        Current values are read in bulk via :meth:`async_get_video_states`; this
        per-field ``<field>Control`` write is used only on user action. The write
        is picture-mode-gated: Standard/Movie/Filmmaker accept it,
        Dynamic/HDR-dynamic reject it with ``-32002`` (raised as
        :class:`SamsungIPControlModeLockedError`), and models that lack the
        method reject it with ``-32601`` (raised as
        :class:`SamsungIPControlUnsupportedError`).
        """
        result = await self._async_request(method, {field: int(value)})
        response_value = result.get(field, value)
        try:
            return int(response_value)
        except (TypeError, ValueError) as ex:
            raise SamsungIPControlError(
                f"invalid {field} response from {method}: {result!r}"
            ) from ex

    async def async_get_speaker_select(self) -> str:
        """Return the current speaker output ("Internal", "External", ...).

        ``speakerSelectControl`` called with no params echoes the current
        output, capitalized ("Internal"/"External") — unlike the mirror field
        in ``getTVStates`` which reports it lowercase.

        Some Q-Symphony firmware returns ``null`` from this dedicated getter
        while ``getTVStates.speakerSelect`` still contains the active external
        device ID. Fall back to that snapshot so callers can resolve the ID
        against ``externalSpeakerControl``.
        """
        result = await self._async_request("speakerSelectControl")
        value = result.get("speakerSelect")
        if not isinstance(value, str) or not value:
            states = await self.async_get_tv_states()
            value = states.get("speakerSelect")
        if not isinstance(value, str) or not value:
            raise SamsungIPControlError(
                "no speakerSelect in speakerSelectControl or getTVStates response"
            )
        return value

    async def async_set_speaker_select(self, value: str) -> None:
        """Switch the speaker output to a public target.

        Verified on Frame 2024/2025: "Internal" and "AudioOut/Optical" are
        accepted; "External" alone is rejected — switching to a specific
        external device (HDMI-eARC receiver, ...) must go through
        :meth:`async_set_external_speaker` with the device's name/id.
        """
        if value not in SPEAKER_SELECT_OPTIONS:
            raise SamsungIPControlError(
                f"speakerSelect must be one of {', '.join(SPEAKER_SELECT_OPTIONS)}"
            )
        await self._async_request("speakerSelectControl", {"speakerSelect": value})

    async def async_get_external_speakers(self) -> list[dict[str, str]]:
        """Return the available external speakers as [{deviceName, deviceId}].

        ``externalSpeakerControl`` called with no params returns a JSON array
        of the currently available external audio devices (e.g.
        ``[{"deviceName": "CINEMA 60(HDMI-eARC)", "deviceId": "RCV-1"}]``) —
        or ``{}`` when none is reachable (receiver powered off).
        """
        result = await self._async_request("externalSpeakerControl")
        devices = result.get(LIST_RESULT_KEY, [])
        return [
            dev
            for dev in devices
            if isinstance(dev, dict) and dev.get("deviceName") and dev.get("deviceId")
        ]

    async def async_set_external_speaker(self, name: str, device_id: str) -> None:
        """Switch the speaker output to a specific external device.

        Requires a device currently listed by
        :meth:`async_get_external_speakers`; the TV answers ``-32002`` for an
        unknown/unreachable device (raised as
        :class:`SamsungIPControlModeLockedError`).
        """
        await self._async_request(
            "externalSpeakerControl",
            {"deviceName": name, "deviceId": device_id},
        )

    async def async_get_mute(self) -> bool:
        """Return whether the TV is currently muted."""
        result = await self._async_request("muteControl")
        value = result.get("mute")
        if value not in ("muteOn", "muteOff"):
            raise SamsungIPControlError(f"unexpected mute response: {result!r}")
        return value == "muteOn"

    async def async_set_mute(self, mute: bool) -> bool:
        """Set and return whether the TV is muted.

        ``muteControl`` is the only mute setter that works via IP Control on
        a Frame 2024/2025 — the matching field in ``getTVStates`` is
        read-only.
        """
        target = "muteOn" if mute else "muteOff"
        result = await self._async_request("muteControl", {"mute": target})
        value = result.get("mute", target)
        if value not in ("muteOn", "muteOff"):
            raise SamsungIPControlError(f"unexpected mute response: {result!r}")
        return value == "muteOn"

    async def async_get_volume(self) -> int:
        """Return the absolute volume (0-100) when supported.

        0-100 is the protocol range, measured: the QN55LS03FAFXZA firmware
        declares ``volume`` int ``0..100`` and accepts the full range, and a
        2013 UE27F6000 accepted 50/60/80/100. The 0-50 in the Savant 2017
        profile is that driver's own slider bound, not a TV constraint.

        Raises ``SamsungIPControlUnsupportedError`` (-32601) on a TV that
        does not implement the method — but note that the same error is
        raised in art/ambient mode by a TV that does, so callers must not
        treat one -32601 as a permanent verdict.
        """
        result = await self._async_request("directVolumeControl")
        value = result.get("volume")

        try:
            volume = int(value)
        except (TypeError, ValueError) as ex:
            raise SamsungIPControlError(
                f"invalid directVolumeControl response: {result!r}"
            ) from ex

        if not 0 <= volume <= 100:
            raise SamsungIPControlError(
                f"volume out of range in directVolumeControl response: {result!r}"
            )

        return volume

    async def async_set_volume(self, value: int) -> int:
        """Set and return the absolute volume (0-100) when supported."""
        volume = int(value)

        if not 0 <= volume <= 100:
            raise SamsungIPControlError("volume must be between 0 and 100")

        result = await self._async_request(
            "directVolumeControl",
            {"volume": volume},
        )
        response_value = result.get("volume", volume)

        try:
            response_volume = int(response_value)
        except (TypeError, ValueError) as ex:
            raise SamsungIPControlError(
                f"invalid directVolumeControl response: {result!r}"
            ) from ex

        if not 0 <= response_volume <= 100:
            raise SamsungIPControlError(
                f"volume out of range in directVolumeControl response: {result!r}"
            )

        return response_volume

    async def async_volume_up(self) -> None:
        """Step the volume up by one using relative IP Control.

        There is no getter: the call is fire-and-forget, matching the
        WebSocket ``KEY_VOLUP`` semantics it replaces.

        This is the volume setter that works everywhere. For an absolute
        level use :meth:`async_set_volume` when the TV implements it —
        which is probed per device, not inferred from the model: the
        earlier claim here that ``directVolumeControl`` is absent on Frames
        came from a ``-32601`` whose display mode was never recorded, and
        that method is dispatched from a table that is inactive in
        art/ambient mode. See ``IP_Control_Protocol_Reference.md``.
        """
        await self._async_request("volumeUpDnControl", {"control": "volumeUp"})

    async def async_volume_down(self) -> None:
        """Step the volume down by one. See :meth:`async_volume_up`."""
        await self._async_request("volumeUpDnControl", {"control": "volumeDn"})

    async def async_get_device_information(self) -> dict[str, str]:
        """Return the TV's model, firmware version and serial number."""
        result = await self._async_request("getDeviceInformation")
        model_id = result.get("modelID")
        if not isinstance(model_id, str):
            raise SamsungIPControlError(
                f"no modelID in getDeviceInformation response: {result!r}"
            )
        return {
            "modelID": model_id,
            "FWVersion": str(result.get("FWVersion", "")),
            "serialNumber": str(result.get("serialNumber", "")),
        }

    async def async_get_picture_mode(self) -> str:
        """Return the current picture mode via ``pictureModeControl``.

        The value is the TV's OCF name (``Standard``, ``Movie``,
        ``FilmmakerMode``, ``StandardHDR`` while HDR content plays), not the
        translated menu label. The method sits in the firmware's none-ambient
        dispatch map: it answers ``-32601`` (raised as
        :class:`SamsungIPControlUnsupportedError`) while art or ambient is on
        screen, and on models without it.
        """
        result = await self._async_request("pictureModeControl")
        value = result.get("pictureMode")
        if not isinstance(value, str) or not value:
            raise SamsungIPControlError(f"no pictureMode in response: {result!r}")
        return value

    async def async_set_picture_mode(
        self, value: str, fallback: str | None = None
    ) -> str:
        """Set the picture mode via ``pictureModeControl`` and return the echo.

        ``value`` is an OCF name (see :data:`PICTURE_MODE_OPTIONS`). A name the
        TV does not offer on the current input answers ``-32002`` (raised as
        :class:`SamsungIPControlModeLockedError`); ``fallback``, when given, is
        tried once in that case (the HDR variant of the same mode).
        """
        if not isinstance(value, str) or not value:
            raise SamsungIPControlError("picture mode must not be empty")
        try:
            result = await self._async_request(
                "pictureModeControl", {"pictureMode": value}
            )
        except SamsungIPControlModeLockedError:
            if not fallback or fallback == value:
                raise
            value = fallback
            result = await self._async_request(
                "pictureModeControl", {"pictureMode": value}
            )
        response_value = result.get("pictureMode", value)
        if not isinstance(response_value, str) or not response_value:
            raise SamsungIPControlError(f"invalid pictureMode response: {result!r}")
        return response_value

    async def async_set_input_source(self, value: str) -> str:
        """Select an input source via local IP Control."""
        result = await self._async_request(
            "inputSourceControl",
            {"inputSource": value},
        )
        response_value = result.get("inputSource", value)
        if not isinstance(response_value, str) or not response_value:
            raise SamsungIPControlError(f"invalid inputSource response: {result!r}")
        return response_value

    async def async_panel_shows_art(self) -> bool | None:
        """Whether the PANEL is displaying art right now, or None if unknown.

        Read from ``getTVStates.pictureMode``, which is ``"Ambient"`` exactly
        while art is on screen. This is the signal to consult before WRITING
        art mode: it is independent of the ``artModeControl`` flag, which can
        wedge "on" on some firmware (the wedge this integration documents on a
        QE55LS03D), and of the WebSocket art channel, which can go stale.

        PowerState is checked first and wins, exactly as in
        :meth:`async_get_art_mode`: a Frame in standby still answers
        getTVStates with a STALE ``pictureMode`` (typically ``"Ambient"``), so
        without this a write guard reads art-on for a dark panel and refuses to
        wake it — the panel never comes back into art. Art Mode itself reports
        ``powerOn``, so this only filters a genuinely powered-off TV.

        A generated ``Gen_<n>`` id can be a stale snapshot with art on screen
        (#447), so it is settled with :meth:`async_generated_mode_is_art`
        first. That reads the flag, but never trusts it alone: a wedged flag
        over a real home screen gets a real mode from ``pictureModeControl``
        and still reads as not art.
        """
        if await self.async_get_power_state() == "powerOff":
            return None
        states = await self._async_request("getTVStates")
        mode = states.get("pictureMode")
        if not isinstance(mode, str) or not mode:
            return None
        if await self.async_generated_mode_is_art(mode) is True:
            return True
        return mode == "Ambient"

    async def async_get_tv_states(self) -> dict[str, Any]:
        """Return the TV's general state snapshot (read-only).

        ``getTVStates`` reports, on recent Samsung TVs:
        ``speakerSelect, volume, mute, pictureSize, pictureMode, soundMode,
        inputSource``. Availability of matching setters is model-dependent.
        Some TVs may reject setters such as ``inputSourceControl`` with
        ``-32601``, while others support direct local control. Setting values
        without a supported local setter must go through SmartThings /
        the WebSocket.
        """
        return await self._async_request("getTVStates")

    async def async_get_channel(self) -> dict[str, Any]:
        """Return the current tuner channel state, when supported.

        Some tuner-equipped Samsung TVs expose ``atvDtv``, ``airCable`` and
        ``channelNum`` through ``directChannelControl``. Models without this
        capability may return ``-32601``.
        """
        return await self._async_request("directChannelControl")

    async def async_get_video_states(self) -> dict[str, Any]:
        """Return the TV's picture-level snapshot (read-only).

        ``getVideoStates`` reports ``contrast, sharpness, brightness, color,
        tint`` on a Frame 2024/2025. These ARE writable via their dedicated
        ``<field>Control`` methods (see :meth:`async_set_video_setting`) when
        the picture mode allows it — Dynamic/HDR-dynamic reject the write with
        ``-32002``. This bulk getter stays available for diagnostics.
        """
        return await self._async_request("getVideoStates")

    async def async_open_browser(self, url: str) -> None:
        """Open a URL in the Samsung web browser using IP Control."""
        if not url:
            raise SamsungIPControlError("browser URL must not be empty")

        await self._async_request(
            "directAccessControl",
            {
                "applicationName": "webBrowser",
                "url": url,
            },
        )

    # -- transport -----------------------------------------------------------

    async def _async_request(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        include_token: bool = True,
        timeout: int = CMD_TIMEOUT,
    ) -> dict[str, Any]:
        """Run a JSON-RPC request in the executor and return the `result` dict.

        Serialized per host: the TV resets overlapping connections on port 1516,
        so only one call to a given host runs at a time (across every
        SamsungIPControl instance). A call made inside ``priority_requests``
        overtakes the background polls already queued on that gate.
        """
        gate = _host_lock(self._host)
        priority = _PRIORITY_REQUEST.get()
        read_only = (
            method in _SHAREABLE_READ_METHODS and params is None and include_token
        )
        # Only background reads are short-circuited: see _UNREACHABLE_UNTIL.
        breaker_applies = params is None and include_token and not priority

        async def request(
            flight: _SharedRead | None = None,
            expected_context: tuple | None = None,
        ) -> dict[str, Any]:
            async with gate.acquire(priority=priority):
                if flight is not None:
                    if (self._port, self._token) != expected_context:
                        raise _ReadContextChanged
                    flight.started = True
                if breaker_applies:
                    self._raise_if_unreachable()
                started = time.monotonic()
                try:
                    result = await self._hass.async_add_executor_job(
                        self._sync_request, method, params, include_token, timeout
                    )
                except SamsungIPControlTransportError:
                    if include_token:
                        self._note_transport_failure(time.monotonic() - started)
                    raise
                except SamsungIPControlError:
                    # The TV answered, even if only with an error.
                    _UNREACHABLE_UNTIL.pop((self._host, self._port), None)
                    raise
                _UNREACHABLE_UNTIL.pop((self._host, self._port), None)
                return result

        if read_only and not priority:
            # A write separates queued reads so replies cannot predate the command.
            while True:
                context = (self._port, self._token)
                key = (
                    id(self._hass),
                    context[0],
                    sha256((context[1] or "").encode()).digest(),
                    method,
                    timeout,
                    gate._read_generation,
                )

                async def queued_read(
                    flight: _SharedRead, expected: tuple = context
                ) -> dict[str, Any]:
                    return await request(flight, expected)

                try:
                    return await gate.share_queued_read(key, queued_read)
                except _ReadContextChanged:
                    # Pairing may change the token while this read waits for the gate.
                    continue
        if not read_only:
            gate._read_generation += 1
        return await request()

    def _raise_if_unreachable(self) -> None:
        """Fail at once while the endpoint is marked unreachable (#409)."""
        until = _UNREACHABLE_UNTIL.get((self._host, self._port))
        if until is None:
            return
        remaining = until - time.monotonic()
        if remaining <= 0:
            # Expired: this call is the probe.
            _UNREACHABLE_UNTIL.pop((self._host, self._port), None)
            return
        raise SamsungIPControlTransportError(
            f"transport failure talking to {self._host}:{self._port}: skipped, "
            f"the TV stopped answering moments ago (next attempt in "
            f"{remaining:.0f}s)"
        )

    def _note_transport_failure(self, elapsed: float) -> None:
        """Open the breaker after a failure that cost time."""
        if elapsed < _SLOW_FAILURE:
            return
        key = (self._host, self._port)
        if key not in _UNREACHABLE_UNTIL:
            _LOGGER.debug(
                "IP Control: %s:%s did not answer within %.1fs; background "
                "reads will skip it for %.0fs",
                self._host,
                self._port,
                elapsed,
                _UNREACHABLE_BACKOFF,
            )
        _UNREACHABLE_UNTIL[key] = time.monotonic() + _UNREACHABLE_BACKOFF

    def _build_ssl_context(self, legacy: bool) -> ssl.SSLContext:
        """Build the SSL context for talking to the TV.

        Does file system I/O (CA cert loading) — must only be called from the
        executor, never on the event loop.

        :param legacy: when ``True``, lower OpenSSL's security level so the
            handshake accepts the weak DH group used by older Samsung TVs
            (Tizen <= 5.5, ~2020 Frames).
        """
        ctx = ssl.create_default_context()
        # Panels present a self-signed certificate.
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        if legacy:
            try:
                # SECLEVEL=0 (not 1): some ~2020 Frames negotiate a DH group
                # smaller than 1024 bits, which SECLEVEL=1 still rejects with
                # "dh key too small". These are local, self-signed panels we
                # already talk to with CERT_NONE, so dropping to SECLEVEL=0 (the
                # most permissive) is safe and strictly looser than SECLEVEL=1.
                ctx.set_ciphers("DEFAULT@SECLEVEL=0")
            except ssl.SSLError as ex:
                _LOGGER.warning(
                    "Could not lower TLS security level for %s: %s", self._host, ex
                )
        return ctx

    def _sync_request(
        self,
        method: str,
        params: dict[str, Any] | None,
        include_token: bool,
        timeout: int,
    ) -> dict[str, Any]:
        """Blocking JSON-RPC request — runs in the executor.

        Retries once with @SECLEVEL=0 on a "dh key too small" SSL error so the
        client transparently handles older Samsung TVs.
        """
        body: dict[str, Any] = {
            "jsonrpc": JSONRPC_VERSION,
            "id": 1,
            "method": method,
        }
        if include_token:
            if not self._token:
                raise SamsungIPControlAuthError("no access token — pairing required")
            merged: dict[str, Any] = {"AccessToken": self._token}
            if params:
                merged.update(params)
            body["params"] = merged
        elif params:
            body["params"] = params

        payload = json.dumps(body).encode("utf-8")
        raw = self._sync_post(payload, timeout)

        try:
            data = json.loads(raw)
        except json.JSONDecodeError as ex:
            raise SamsungIPControlError(f"non-JSON response: {raw!r}") from ex

        # The TV reports JSON-RPC errors in TWO shapes: the spec-compliant
        # nested {"error": {"code", "message"}}, AND a flat top-level form
        # {"code": -32700, "message": "Parse error"} with no "result" key
        # (observed e.g. when the AccessToken is stale/invalid). The flat form
        # must be detected explicitly, otherwise a real error slips through as
        # a fake empty success.
        error = data.get("error")
        if error is None and "code" in data and "result" not in data:
            error = {"code": data.get("code"), "message": data.get("message")}
        if error is not None:
            code = error.get("code") if isinstance(error, dict) else None
            message = (
                error.get("message", str(error))
                if isinstance(error, dict)
                else str(error)
            )
            if code == ERROR_UNAUTHORIZED or (
                code == ERROR_PARSE_STALE_TOKEN and include_token
            ):
                raise SamsungIPControlAuthError(
                    f"token rejected (code {code}): {message} — re-pair required"
                )
            if code == ERROR_NOT_SUPPORTED_MODEL:
                # -32001 "Not supported model": a definitive capability verdict,
                # unlike the ambiguous -32601 below, so it is safe to latch.
                unsupported = SamsungIPControlUnsupportedError(
                    f"TV returned error {code}: {message} — this control is not "
                    "supported on this model"
                )
                unsupported.code = code
                raise unsupported
            if code in SERVER_STATE_CODES:
                # -32000/-32002/-32003: refused in the current state. The
                # picture-mode explanation only applies to the expert picture
                # WRITES it was written for; reads (notably getTVStates) and a
                # volume read on an external speaker output return the same
                # family for unrelated reasons, so the picture-mode advice must
                # not be attached to them.
                if method in PICTURE_WRITE_METHODS:
                    locked = SamsungIPControlModeLockedError(
                        f"{method} returned error {code}: {message} — the TV "
                        "refused it in its current state: the picture mode "
                        "(e.g. Dynamic/HDR-dynamic), the input, the content or "
                        "another setting can block it"
                    )
                else:
                    locked = SamsungIPControlModeLockedError(
                        f"{method} returned error {code}: {message} — the TV "
                        "refused it in its current state; usually transient"
                    )
                locked.code = code
                raise locked
            if code == ERROR_METHOD_NOT_FOUND:
                unsupported = SamsungIPControlUnsupportedError(
                    f"TV returned error {code}: {message} — this method is not "
                    "available right now (it may not exist on this model, or the "
                    "TV may be in Art Mode)"
                )
                unsupported.code = code
                raise unsupported
            raise SamsungIPControlError(f"TV returned error {code}: {message}")

        result = data.get("result")
        if isinstance(result, list):
            # A few getters (e.g. externalSpeakerControl) return a JSON array.
            # Wrap it so the dict return contract holds for every caller;
            # list-aware callers unwrap via LIST_RESULT_KEY.
            return {LIST_RESULT_KEY: result}
        if not isinstance(result, dict):
            return {}
        return result

    def _sync_post(self, payload: bytes, timeout: int) -> str:
        """Issue the HTTPS POST and return the raw response body.

        Builds the SSL context lazily in the executor; retries once with a
        lowered TLS security level on a "dh key too small" error so the client
        works on older Samsung TVs (Tizen <= 5.5).
        """
        for attempt in (0, 1):
            if self._ctx is None:
                self._ctx = self._build_ssl_context(legacy=self._tls_legacy)
            conn = http.client.HTTPSConnection(
                self._host, self._port, timeout=timeout, context=self._ctx
            )
            try:
                # Keep headers minimal: Host (auto) + Content-Length + Accept +
                # Content-Type. skip_accept_encoding suppresses the default
                # "Accept-Encoding: identity" header.
                conn.putrequest("POST", "/", skip_accept_encoding=True)
                conn.putheader("Accept", "application/json")
                conn.putheader("Content-Type", "application/json")
                conn.putheader("Content-Length", str(len(payload)))
                conn.endheaders()
                conn.send(payload)
                resp = conn.getresponse()
                return resp.read().decode("utf-8")
            except ssl.SSLError as ex:
                if (
                    attempt == 0
                    and not self._tls_legacy
                    and "dh key too small" in str(ex).lower()
                ):
                    _LOGGER.debug(
                        "TLS DH key too small from %s — retrying with legacy "
                        "security level",
                        self._host,
                    )
                    self._tls_legacy = True
                    self._ctx = None
                    continue
                raise SamsungIPControlError(
                    f"TLS error talking to {self._host}:{self._port}: {ex}"
                ) from ex
            except (TimeoutError, OSError) as ex:
                raise SamsungIPControlTransportError(
                    f"transport failure talking to {self._host}:{self._port}: {ex}"
                ) from ex
            finally:
                conn.close()
        # Loop only retries on the DH error and re-enters; any other path either
        # returns or raises, so reaching here means both attempts somehow fell
        # through without raising — treat as a generic error rather than crash.
        raise SamsungIPControlError("IP Control request failed after retry")


class PowerOffResult(StrEnum):
    """How an accepted IP Control powerOff ended (#461, #542)."""

    # powerControl read powerOff, or the TV announced go_to_standby.
    OFF = "off"
    # The last read-back of the window clearly said powerOn: the power-off
    # really failed, so any other power-off path is warranted.
    STILL_ON = "still_on"
    # The last read-back went unanswered, or answered something other than
    # powerOn. A TV on its way to standby stops answering, so this most likely
    # is a standby: a KEY_POWER fallback would switch it back on.
    UNKNOWN = "unknown"


async def async_power_off(
    client: SamsungIPControl,
    *,
    standby_announced: Callable[[], bool] | None = None,
) -> PowerOffResult:
    """Send powerOff and wait for the TV to reach standby (#461).

    OFF once powerControl reads ``powerOff``, or once ``standby_announced()``
    says the TV announced its standby since the command (the Art channel's
    go_to_standby). When neither happened within POWER_OFF_CONFIRM_WINDOW,
    the last read-back decides: STILL_ON if it clearly said powerOn, UNKNOWN
    otherwise. Only STILL_ON justifies a KEY_POWER fallback (#542). Raises
    when the powerOff itself fails — nothing was accepted, so falling back at
    once is safe.

    A read-back that fails during the wait is not a reason to fall back: a TV
    on its way to standby may stop answering, and the fallback (KEY_POWER on a
    Frame) is exactly what wakes it back up. The token being rejected is
    still raised.

    User-initiated: runs inside priority_requests, so the read-backs overtake
    queued background polls and are not short-circuited by the endpoint
    breaker.
    """
    with priority_requests():
        await client.async_power_off()
        deadline = time.monotonic() + POWER_OFF_CONFIRM_WINDOW
        while True:
            still_on = False
            try:
                state = await client.async_get_power_state(
                    timeout=POWER_OFF_POLL_TIMEOUT
                )
            except SamsungIPControlAuthError:
                raise
            except SamsungIPControlError as ex:
                _LOGGER.debug("IP Control power-off read-back failed: %s", ex)
            else:
                if state == "powerOff":
                    return PowerOffResult.OFF
                still_on = state == "powerOn"
            if standby_announced is not None and standby_announced():
                return PowerOffResult.OFF
            if time.monotonic() >= deadline:
                return PowerOffResult.STILL_ON if still_on else PowerOffResult.UNKNOWN
            await asyncio.sleep(POWER_OFF_POLL_INTERVAL)


async def async_power_off_confirmed(
    client: SamsungIPControl,
    *,
    standby_announced: Callable[[], bool] | None = None,
) -> bool:
    """Send powerOff; True only once standby is confirmed (see async_power_off)."""
    result = await async_power_off(client, standby_announced=standby_announced)
    return result is PowerOffResult.OFF
