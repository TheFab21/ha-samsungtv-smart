"""Diagnostics support for Samsung TV Smart."""

from __future__ import annotations

import asyncio

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_API_KEY, CONF_ID, CONF_MAC, CONF_TOKEN
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import (
    CONF_ART_LLM_API_KEY,
    CONF_ART_VISION_API_KEY,
    CONF_IP_CONTROL_TOKEN,
    CONF_OAUTH_TOKEN,
    DATA_ART_API,
    DATA_MOBILEBFF,
    DATA_ST_POWER,
    DOMAIN,
)

# Diagnostics are routinely attached to GitHub issues, so every credential in
# entry.data has to be listed here — anything missing is published in clear.
# CONF_API_KEY is the SmartThings PAT; the two art keys are the user's own
# OpenAI/Gemini and Google Vision keys, which are billable and were leaking.
TO_REDACT = {
    CONF_API_KEY,
    CONF_ART_LLM_API_KEY,
    CONF_ART_VISION_API_KEY,
    CONF_IP_CONTROL_TOKEN,
    CONF_MAC,
    CONF_OAUTH_TOKEN,
    CONF_TOKEN,
}

# State attributes that carry a short-lived access token: the entity picture
# URL of media players and cameras, and the camera's own access_token.
STATE_ATTRIBUTES_TO_REDACT = {"access_token", "entity_picture"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict:
    """Return diagnostics for a config entry."""
    diag_data = {"entry": async_redact_data(entry.as_dict(), TO_REDACT)}

    yaml_data = hass.data[DOMAIN].get(entry.unique_id, {})
    if yaml_data:
        diag_data["config_data"] = async_redact_data(yaml_data, TO_REDACT)

    power = _async_power_report(hass, entry)
    if power is not None:
        diag_data["smartthings_power_report"] = power

    entry_data = hass.data[DOMAIN].get(entry.entry_id)
    if isinstance(entry_data, dict):
        mobilebff = entry_data.get(DATA_MOBILEBFF)
        if flags := getattr(mobilebff, "model_flags", None):
            # What the model has: answers most "why is this unavailable".
            diag_data["model_flags"] = dict(flags)
        if art_api := entry_data.get(DATA_ART_API):
            diag_data["frame_art"] = await _async_art_report(art_api)

    device_id = entry.data.get(CONF_ID, entry.entry_id)
    hass_data = _async_device_ha_info(hass, entry, device_id)
    if hass_data:
        diag_data["device"] = hass_data

    return diag_data


async def _async_art_report(art_api) -> dict:
    """What the TV says about the artwork on screen and its Samsung account.

    Without a signed-in account, some models answer their default artwork
    whatever is on screen (#587).
    """
    try:
        async with asyncio.timeout(8):
            signed_in = await art_api.is_account_signed_in()
    except Exception:  # noqa: BLE001 - never lose the diagnostics over this
        signed_in = None
    return {"samsung_account_signed_in": signed_in, **art_api.artwork_report()}


@callback
def _async_device_ha_info(
    hass: HomeAssistant, entry: ConfigEntry, device_id: str
) -> dict | None:
    """Gather information how this TV device is represented in Home Assistant."""

    device_registry = dr.async_get(hass)
    entity_registry = er.async_get(hass)
    # Look the device up among the entry's own devices: async_get_device is
    # deprecated (identifiers are no longer unique across config entries) and
    # its replacement does not exist in older Home Assistant versions.
    hass_device = next(
        (
            device
            for device in dr.async_entries_for_config_entry(
                device_registry, entry.entry_id
            )
            if (DOMAIN, device_id) in device.identifiers
        ),
        None,
    )
    if not hass_device:
        return None

    data = {
        "name": hass_device.name,
        "name_by_user": hass_device.name_by_user,
        "model": hass_device.model,
        "manufacturer": hass_device.manufacturer,
        "sw_version": hass_device.sw_version,
        "disabled": hass_device.disabled,
        "disabled_by": hass_device.disabled_by,
        "entities": {},
    }

    hass_entities = er.async_entries_for_device(
        entity_registry,
        device_id=hass_device.id,
        include_disabled_entities=True,
    )

    for entity_entry in hass_entities:
        if entity_entry.platform != DOMAIN:
            continue
        state = hass.states.get(entity_entry.entity_id)
        state_dict = None
        if state:
            state_dict = dict(state.as_dict())
            # The entity_id is already provided at root level.
            state_dict.pop("entity_id", None)
            # The context doesn't provide useful information in this case.
            state_dict.pop("context", None)
            # Redact the attributes that contain an access token.
            state_dict["attributes"] = async_redact_data(
                state_dict["attributes"], STATE_ATTRIBUTES_TO_REDACT
            )

        data["entities"][entity_entry.entity_id] = {
            "name": entity_entry.name,
            "original_name": entity_entry.original_name,
            "disabled": entity_entry.disabled,
            "disabled_by": entity_entry.disabled_by,
            "entity_category": entity_entry.entity_category,
            "device_class": entity_entry.device_class,
            "original_device_class": entity_entry.original_device_class,
            "icon": entity_entry.icon,
            "original_icon": entity_entry.original_icon,
            "unit_of_measurement": entity_entry.unit_of_measurement,
            "state": state_dict,
        }

    return data


@callback
def _async_power_report(hass: HomeAssistant, entry: ConfigEntry) -> dict | None:
    """The raw SmartThings powerConsumptionReport the power sensors read.

    The sensors only show derived numbers; without the raw report (start, end,
    deltaEnergy, power, energy ...) a wrong power or energy reading cannot be
    traced to what the TV actually sent. It holds no credentials.
    """
    coordinator = hass.data.get(DOMAIN, {}).get(entry.entry_id, {}).get(DATA_ST_POWER)
    if coordinator is None:
        return None
    return {
        "last_update_success": coordinator.last_update_success,
        "report": {
            key: (
                value
                if isinstance(value, (str, int, float, bool, type(None)))
                else str(value)
            )
            for key, value in (coordinator.data or {}).items()
        },
    }
