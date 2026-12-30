"""Diagnostics: the device section without a deprecated call or a leaked token.

Downloading the diagnostics of a 2024 Frame on Home Assistant 2026.12 logged
"calls `device_registry.async_get_device`, which is deprecated … This will stop
working in Home Assistant 2027.8.0". The same diagnostics published the camera
entity's ``access_token`` attribute in clear, although they are routinely
attached to GitHub issues: only ``entity_picture`` was redacted.
"""

import logging
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock

if "pysmartthings" not in sys.modules:
    pysmartthings = ModuleType("pysmartthings")

    class _Names:
        def __getattr__(self, name):
            return name

    pysmartthings.Attribute = _Names()
    pysmartthings.Capability = _Names()
    pysmartthings.SmartThings = object
    sys.modules["pysmartthings"] = pysmartthings

from pytest_homeassistant_custom_component.common import MockConfigEntry  # noqa: E402

from custom_components.samsungtv_smart.const import DATA_ART_API, DOMAIN  # noqa: E402
from custom_components.samsungtv_smart.diagnostics import (  # noqa: E402
    async_get_config_entry_diagnostics,
)
from homeassistant.components.diagnostics import REDACTED  # noqa: E402
from homeassistant.const import CONF_ID  # noqa: E402
from homeassistant.helpers import device_registry as dr  # noqa: E402
from homeassistant.helpers import entity_registry as er  # noqa: E402

TOKEN = "9724e0432cce7ec6ecb95dcccb9a1eb0"


def _entry(hass, device_id="frame-uuid"):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Frame chambre",
        unique_id=device_id,
        data={CONF_ID: device_id},
    )
    entry.add_to_hass(hass)
    hass.data.setdefault(DOMAIN, {})
    return entry


def _device(hass, entry, device_id="frame-uuid"):
    return dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, device_id)},
        name="Frame chambre",
    )


async def test_device_section_found_without_deprecated_call(hass, caplog):
    entry = _entry(hass)
    device = _device(hass, entry)
    camera = er.async_get(hass).async_get_or_create(
        "camera", DOMAIN, "frame-uuid-art", config_entry=entry, device_id=device.id
    )
    hass.states.async_set(camera.entity_id, "idle", {"friendly_name": "Œuvre"})

    with caplog.at_level(logging.WARNING):
        diag = await async_get_config_entry_diagnostics(hass, entry)

    assert diag["device"]["name"] == "Frame chambre"
    assert camera.entity_id in diag["device"]["entities"]
    assert "async_get_device" not in caplog.text


async def test_device_of_another_entry_is_not_reported(hass):
    entry = _entry(hass)
    other = _entry(hass, device_id="other-uuid")
    _device(hass, other, device_id="other-uuid")

    diag = await async_get_config_entry_diagnostics(hass, entry)

    assert "device" not in diag


async def test_camera_access_token_is_redacted(hass):
    entry = _entry(hass)
    device = _device(hass, entry)
    camera = er.async_get(hass).async_get_or_create(
        "camera", DOMAIN, "frame-uuid-art", config_entry=entry, device_id=device.id
    )
    hass.states.async_set(
        camera.entity_id,
        "idle",
        {
            "access_token": TOKEN,
            "entity_picture": f"/api/camera_proxy/{camera.entity_id}?token={TOKEN}",
            "friendly_name": "Œuvre",
        },
    )

    diag = await async_get_config_entry_diagnostics(hass, entry)

    attributes = diag["device"]["entities"][camera.entity_id]["state"]["attributes"]
    assert attributes["access_token"] == REDACTED
    assert attributes["entity_picture"] == REDACTED
    assert attributes["friendly_name"] == "Œuvre"
    assert TOKEN not in str(diag)


async def test_frame_art_section_survives_a_silent_tv(hass):
    entry = _entry(hass)
    report = {"announced": "MY_F0005", "answered": "SAM-F0222"}
    art_api = SimpleNamespace(
        is_account_signed_in=AsyncMock(return_value=False),
        artwork_report=lambda: report,
    )
    hass.data[DOMAIN][entry.entry_id] = {DATA_ART_API: art_api}

    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["frame_art"] == {"samsung_account_signed_in": False, **report}

    art_api.is_account_signed_in.side_effect = TimeoutError
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["frame_art"] == {"samsung_account_signed_in": None, **report}
