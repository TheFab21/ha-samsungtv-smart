"""IP Control picture/eco settings the integration did not expose yet.

Every setting below was accepted, read and written, in normal viewing on a
QN55LS03FAFXZA (2025 Frame, firmware T-PTMFAKUC-0090-1296.8) - see
notes/QN55LS03FAFXZA/IPCONTROL_DECOMPILED.md, "Expert Picture Methods" - or on a
TQ65S95HFTXXC (2026 S95H, Tizen 10) - see notes/TQ65S95HFTXXC/IPCONTROL_LIVE.md -
or on a QE65S99HATXXU (2026 S99H) - see notes/QE65S99HATXXU/IPCONTROL_LIVE.md -
or on a QE55LS03DAUXXN (2024 Frame) - see notes/QE55LS03DAUXXN/IPCONTROL_LIVE.md.
Values a TV rejected are not offered. One exception, localDimmingControl: no
measured TV has dimming zones, so its values come from the TV's own menu table
(Tizen 10) and nobody has written them yet. Like the other IP Control picture
entities they answer only in normal viewing (not in Art Mode or while off), so
they poll only then and are unavailable otherwise.

Left out on purpose: pictureSizeControl (its getter works but every write was
refused with -32002), gammaModeControl (only BT.1886 is accepted in SDR, so a
selector has one usable value), WB2Point/WB20Point white balance (six gains
with no known ranges - writing guesses would wreck a calibration) and
firstScreenAppControl (lists app names only, and its launch was refused).
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
import time

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_OFF
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo

from .api.ipcontrol import (
    SamsungIPControl,
    SamsungIPControlAuthError,
    SamsungIPControlError,
    SamsungIPControlModeLockedError,
)
from .api.mobilebff import QUICK_MEDIA_SWITCHING, SamsungMobileBFF
from .const import (
    CONF_ENABLE_IP_CONTROL,
    CONF_IP_CONTROL_TOKEN,
    DATA_MOBILEBFF,
    DOMAIN,
    ip_control_port,
)
from .token_notify import METHOD_IP_CONTROL, clear_token_problem, notify_token_problem

_LOGGER = logging.getLogger(__name__)

# What blocks Auto Motion Plus. None of it is known here when a write is refused,
# so the error lists what to check. Quick Media Switching: measured on a 2024
# Frame, with and without it. Input type PC (Game Mode off) and Game Mode (type
# game console): refused on a 2026 Frame, which took it with Game Mode off (see
# notes/GQ55LS03HAUXZG/IPCONTROL_LIVE.md), and both are blockers in the firmware
# (notes/T-PTMHDEUC/PICTURE_SETTINGS_GATING.md).
_CHECK_INPUT = "check on the TV that this input's type is not PC and that Game Mode"
_INPUT_OK = f"{_CHECK_INPUT} is off"
_INPUT_OK_QMS = f"{_CHECK_INPUT} and Quick Media Switching are off for it"
_CUSTOM_FIRST = "set Auto Motion Plus to Custom first; if that is refused too, "
NEEDS_MOTION_ALLOWED = _INPUT_OK_QMS
NEEDS_CUSTOM_MOTION = f"{_CUSTOM_FIRST}{_INPUT_OK_QMS}"
# The same advice for a model without Quick Media Switching.
_NEEDS_WITHOUT_QMS = {
    NEEDS_MOTION_ALLOWED: _INPUT_OK,
    NEEDS_CUSTOM_MOTION: f"{_CUSTOM_FIRST}{_INPUT_OK}",
}
NEEDS_HDR = "it can only be changed while HDR content is playing"

# Seconds between two reads of one setting. Home Assistant polls a platform at
# its own SCAN_INTERVAL, and this integration's switch platform uses 5 s for the
# Art Mode switch, so without this every expert switch read the TV every 5 s.
# The values rarely change; a write reads its echo, so 30 s loses nothing.
IP_SETTING_POLL_INTERVAL = 30.0


@dataclass(frozen=True)
class IPSetting:
    """One ``<x>Control`` JSON-RPC setting and how it is shown."""

    key: str  # translation key and unique_id suffix
    method: str
    param: str
    icon: str
    # select: option key (translated, lowercase) -> the TV's value
    options: dict[str, str] | None = None
    # select: other spellings the TV reports -> option key. Read only: the
    # values in ``options`` are the ones written.
    read_aliases: dict[str, str] | None = None
    # number
    min_value: int | None = None
    max_value: int | None = None
    # select: a value the TV reports that is not in ``options`` is added to
    # them, so a mode this model has but no measured TV had is offered once
    # seen (and written back as the TV reported it). Learned values are kept
    # across restarts and reloads.
    learn: bool = False
    # select with ``learn``: values that come together. The TV reporting any
    # value that starts with ``linked_prefix`` offers all of ``linked``.
    linked_prefix: str | None = None
    linked: tuple[str, ...] = ()
    # select with ``learn``: the getTVStates field with the same value, read by
    # the shared state poll more often than this entity reads the TV.
    state_field: str | None = None
    # What the TV needs before it takes a write, added to the error shown when
    # it refuses one with -32002: the code alone never says why.
    needs: str | None = None
    # The TV also lists it in its quick settings. It does not announce there a
    # change made over IP Control, so that list is read again after a write.
    in_quick_settings: bool = False


IP_SELECTS = (
    IPSetting(
        "ip_auto_motion_plus",
        "autoMotionPlusControl",
        "autoMotionPlus",
        "mdi:motion-play-outline",
        options={"off": "Off", "auto": "Auto", "custom": "Custom"},
        needs=NEEDS_MOTION_ALLOWED,
        in_quick_settings=True,
    ),
    # The next four settings (this one, the two sliders and the LED Clear Motion
    # switch) are written only while Auto Motion Plus is on Custom. The menu
    # calls this one Noise Reduction.
    IPSetting(
        "ip_digital_clean_view",
        "digitalCleanViewControl",
        "digitalCleanView",
        "mdi:blur-off",
        options={"off": "Off", "standard": "Standard", "high": "High"},
        needs=NEEDS_CUSTOM_MOTION,
    ),
    IPSetting(
        "ip_apply_picture_settings",
        "applyPictureSettingsControl",
        "applyPictureSettings",
        "mdi:television-shimmer",
        options={"current_source": "CurrentSource", "all_sources": "AllSources"},
    ),
    # The TV menu's three values. The 2025 Frame answered -32002 to the getter,
    # so this select is simply unavailable there; the S95H accepted all three.
    IPSetting(
        "ip_peak_brightness",
        "peakBrightnessControl",
        "peakBrightness",
        "mdi:brightness-7",
        options={"off": "Off", "medium": "Medium", "high": "High"},
    ),
    # Off / Low / High on both sets; "Medium" is refused.
    IPSetting(
        "ip_contrast_enhancer",
        "contrastEnhancerControl",
        "contrastEnhancer",
        "mdi:contrast-box",
        options={"off": "Off", "low": "Low", "high": "High"},
        in_quick_settings=True,
    ),
    # The menu's two values, accepted on the S99H with HDR content playing.
    # Off / On / Dynamic are refused. Frames report the menu index instead of
    # the word: on the 2024 one, writing Static reads back "0" and Active "1".
    # The setter is refused with -32002 in SDR, where the getter still answers.
    IPSetting(
        "ip_hdr_tone_mapping",
        "HDRToneMappingControl",
        "HDRToneMapping",
        "mdi:chart-bell-curve-cumulative",
        options={"active": "Active", "static": "Static"},
        read_aliases={"0": "static", "1": "active"},
        needs=NEEDS_HDR,
    ),
    # Accepted and read back as words in SDR and HDR on the 2024 Frame, and
    # accepted on the 2025 one. The menu's fourth value, "Normal", is refused.
    IPSetting(
        "ip_color_space",
        "colorSpaceControl",
        "colorSpace",
        "mdi:palette-outline",
        options={"auto": "Auto", "native": "Native", "custom": "Custom"},
        in_quick_settings=True,
    ),
    # Not tried on a TV that has it. The three values and their indexes are the
    # ones of the TV's menu table. Sets without dimming zones refuse the getter
    # (three standard Frames and an OLED did), so it stays unavailable there.
    IPSetting(
        "ip_local_dimming",
        "localDimmingControl",
        "localDimming",
        "mdi:television-ambient-light",
        options={"low": "Low", "standard": "Standard", "high": "High"},
        read_aliases={"1": "low", "2": "standard", "3": "high"},
    ),
    # Read by the sound mode sensor through getTVStates, written here (#523).
    # Standard and Amplify are on nearly every TV. The 2025 Frame also took
    # Movie and Music and refused the menu label "Adaptive Sound", whose
    # internal name is not known, so any other mode is learned when reported.
    # A soundbar on HDMI ARC has modes of its own under External* names, and
    # Standard is then refused with -32002. All six below were set and read
    # back on a QN65LS03AAFXZA with a B6 soundbar (#555). They are offered only
    # once the TV reports one: a TV without a soundbar has none of them.
    IPSetting(
        "ip_sound_mode",
        "soundModeControl",
        "soundMode",
        "mdi:surround-sound",
        options={"standard": "Standard", "amplify": "Amplify"},
        learn=True,
        linked_prefix="External",
        linked=(
            "ExternalStandard",
            "External3DSurround",
            "ExternalDTSVirtualX",
            "ExternalBassBoost",
            "ExternalGame",
            "ExternalAdaptive",
        ),
        state_field="soundMode",
        in_quick_settings=True,
    ),
)

# Off/On settings, shown as switches.
IP_SWITCHES = (
    IPSetting(
        "ip_auto_hdr_remastering",
        "autoHDRRemasteringControl",
        "autoHDRRemastering",
        "mdi:hdr",
    ),
    IPSetting(
        "ip_brightness_optimization",
        "brightnessOptimizationControl",
        "brightnessOptimization",
        "mdi:brightness-auto",
    ),
    IPSetting(
        "ip_motion_lighting",
        "motionLightingControl",
        "motionLighting",
        "mdi:motion-sensor",
    ),
    IPSetting(
        "ip_auto_power_saving",
        "autoPowerSavingControl",
        "autoPowerSaving",
        "mdi:leaf",
    ),
    # The quick-settings "Energy Saving Solution" tile. While it is On the TV
    # caps the backlight and refuses backlightControl writes with -32002, so
    # anyone driving the backlight from HA wants to see and clear this one;
    # the quick-setting select (qs_energy_saving_solution) covers the same
    # tile over the local mobilebff channel on TVs that have it.
    IPSetting(
        "ip_energy_saving_solution",
        "energySavingSolutionControl",
        "energySavingSolution",
        "mdi:leaf-circle-outline",
        in_quick_settings=True,
    ),
    IPSetting(
        "ip_led_clear_motion",
        "AMP.LEDClearMotionControl",
        "AMP.LEDClearMotion",
        "mdi:led-on",
        needs=NEEDS_CUSTOM_MOTION,
    ),
)

IP_NUMBERS = (
    IPSetting(
        "ip_gamma_bt1886",
        "gamma.BT1886Control",
        "gamma.BT1886",
        "mdi:gamma",
        min_value=-3,
        max_value=3,
    ),
    # 3 and 10 accepted; 0 to 10 is the range of the TV's own menu.
    IPSetting(
        "ip_blur_reduction",
        "AMP.blurReductionControl",
        "AMP.blurReduction",
        "mdi:blur",
        min_value=0,
        max_value=10,
        needs=NEEDS_CUSTOM_MOTION,
    ),
    IPSetting(
        "ip_judder_reduction",
        "AMP.judderReductionControl",
        "AMP.judderReduction",
        "mdi:filmstrip",
        min_value=0,
        max_value=10,
        needs=NEEDS_CUSTOM_MOTION,
    ),
)


def ip_control_active(entry: ConfigEntry) -> bool:
    """True when IP Control is paired AND enabled in the options."""
    return bool(entry.data.get(CONF_IP_CONTROL_TOKEN)) and entry.options.get(
        CONF_ENABLE_IP_CONTROL, True
    )


def tv_normal_viewing(hass: HomeAssistant, entry_id: str) -> bool:
    """True when the TV is on for normal viewing (not off, not Art Mode).

    These methods answer -32601 outside normal viewing, and polling a TV that
    has left the network costs ~7.8 s a call (#248), so they only poll then.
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


class IPSettingEntity:
    """Shared plumbing: client, availability, read and write with error mapping.

    Subclasses implement ``_apply(value)`` to store a value read from or
    written to the TV in the entity's own state.
    """

    _attr_has_entity_name = True
    _attr_should_poll = True
    _attr_entity_registry_enabled_default = False

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        host: str,
        device_name: str,
        device_unique_id: str,
        setting: IPSetting,
    ) -> None:
        self.hass = hass
        self._entry_id = entry.entry_id
        self._host = host
        self._device_name = device_name
        self._device_unique_id = device_unique_id
        self._setting = setting
        self._ip_control: SamsungIPControl | None = None
        self._ip_control_token: str | None = None
        self._live = False
        self._last_read: float | None = None
        self._attr_unique_id = f"{device_unique_id}_{setting.key}"
        self._attr_translation_key = setting.key
        self._attr_icon = setting.icon

    @property
    def device_info(self) -> DeviceInfo:
        """Link this entity to the TV device."""
        return DeviceInfo(identifiers={(DOMAIN, self._device_unique_id)})

    @property
    def available(self) -> bool:
        """Available only while IP Control is active and the last read worked."""
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        return bool(entry and ip_control_active(entry) and self._live)

    def _title(self) -> str:
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        return entry.title if entry else (self._device_name or "this Samsung TV")

    def _client(self) -> SamsungIPControl | None:
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        if entry is None or not ip_control_active(entry):
            self._ip_control = None
            self._ip_control_token = None
            return None
        token = entry.data.get(CONF_IP_CONTROL_TOKEN)
        if self._ip_control is None or self._ip_control_token != token:
            self._ip_control = SamsungIPControl(
                self.hass, self._host, port=ip_control_port(entry.data), token=token
            )
            self._ip_control_token = token
        return self._ip_control

    def _apply(self, value) -> None:  # pragma: no cover - abstract
        raise NotImplementedError

    def _clear(self) -> None:
        self._live = False
        self._apply(None)

    async def async_update(self) -> None:
        """Read the setting, only in normal viewing, at most every 30 s."""
        if not tv_normal_viewing(self.hass, self._entry_id):
            # Read again as soon as normal viewing is back.
            self._last_read = None
            self._clear()
            return
        client = self._client()
        if client is None:
            self._last_read = None
            self._clear()
            return
        now = time.monotonic()
        if (
            self._last_read is not None
            and 0 <= now - self._last_read < IP_SETTING_POLL_INTERVAL
        ):
            return
        self._last_read = now
        try:
            value = await client.async_get_setting(
                self._setting.method, self._setting.param
            )
        except SamsungIPControlAuthError as ex:
            _LOGGER.warning(
                "IP Control %s read for %s: token rejected (%s) - re-pair via "
                "the integration options",
                self._setting.method,
                self._host,
                ex,
            )
            self._clear()
            notify_token_problem(
                self.hass, self._entry_id, METHOD_IP_CONTROL, self._title()
            )
        except SamsungIPControlError as ex:
            _LOGGER.debug(
                "Could not read IP Control %s for %s: %s",
                self._setting.method,
                self._host,
                ex,
            )
            self._clear()
        else:
            self._live = True
            self._apply(value)
            clear_token_problem(self.hass, self._entry_id, METHOD_IP_CONTROL)

    async def _async_write(self, value) -> None:
        """Write the setting and keep what the TV echoes."""
        client = self._client()
        if client is None:
            raise HomeAssistantError(
                "IP Control is not paired or is disabled for this TV."
            )
        try:
            echoed = await client.async_set_setting(
                self._setting.method, self._setting.param, value
            )
        except SamsungIPControlAuthError as ex:
            self._clear()
            notify_token_problem(
                self.hass, self._entry_id, METHOD_IP_CONTROL, self._title()
            )
            raise HomeAssistantError(f"IP Control token rejected: {ex}") from ex
        except SamsungIPControlModeLockedError as ex:
            # TV-side state (picture mode, input, content) - not a pairing
            # problem, so the entity stays available for the next attempt.
            if await self._custom_motion_is_set(client):
                raise HomeAssistantError(
                    "The TV refuses this value although Auto Motion Plus is on "
                    f"Custom: this model may not have it (error {ex.code})"
                ) from ex
            if needs := self._needs():
                # The condition was measured: the client's general advice (picture
                # mode, input...) would only contradict it.
                raise HomeAssistantError(
                    f"The TV refuses this right now: {needs} " f"(error {ex.code})"
                ) from ex
            raise HomeAssistantError(f"The TV refuses this right now ({ex})") from ex
        except SamsungIPControlError as ex:
            self._clear()
            raise HomeAssistantError(f"IP Control write failed: {ex}") from ex
        self._live = True
        self._last_read = time.monotonic()
        self._apply(echoed)
        clear_token_problem(self.hass, self._entry_id, METHOD_IP_CONTROL)
        self.async_write_ha_state()
        if self._setting.in_quick_settings:
            self._refresh_quick_settings()

    def _mobilebff(self) -> SamsungMobileBFF | None:
        """The TV's quick-settings channel, once it is set up."""
        data = getattr(self.hass, "data", None) or {}
        entry_data = data.get(DOMAIN, {}).get(self._entry_id)
        if not isinstance(entry_data, dict):
            return None
        return entry_data.get(DATA_MOBILEBFF)

    async def _custom_motion_is_set(self, client) -> bool:
        """Whether a setting that needs Auto Motion Plus on Custom has it.

        A Frame 2023 takes noise reduction Off and Standard there but not High,
        so advising Custom again would send the user in circles.
        """
        if self._setting.needs != NEEDS_CUSTOM_MOTION:
            return False
        try:
            value = await client.async_get_setting(
                "autoMotionPlusControl", "autoMotionPlus"
            )
        except SamsungIPControlError:
            return False
        return str(value).lower() == "custom"

    def _needs(self) -> str | None:
        """What the TV needs for this write, as far as it applies to the model."""
        needs = self._setting.needs
        if needs not in _NEEDS_WITHOUT_QMS:
            return needs
        flags = getattr(self._mobilebff(), "model_flags", {})
        if flags.get(QUICK_MEDIA_SWITCHING) is False:
            return _NEEDS_WITHOUT_QMS[needs]
        return needs

    def _refresh_quick_settings(self) -> None:
        """Have the quick-settings entities pick up the change just written."""
        if (mobilebff := self._mobilebff()) is not None:
            mobilebff.schedule_settings_refresh()
