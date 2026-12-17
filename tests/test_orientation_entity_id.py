"""Keep the existing orientation entity registry entry."""

from unittest.mock import patch

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.samsungtv_smart.const import DOMAIN
from custom_components.samsungtv_smart.sensor import (
    FrameOrientationSensor,
    _orientation_unique_id,
)
from homeassistant.helpers import entity_registry as er


async def test_existing_minor_version_entry_sets_up(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="TV",
        version=1,
        minor_version=1,
    )
    entry.add_to_hass(hass)

    with patch(
        "custom_components.samsungtv_smart.async_setup_entry", return_value=True
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)

    assert entry.minor_version == 1


def test_new_entry_uses_mode_independent_unique_id(hass):
    entry = MockConfigEntry(domain=DOMAIN, title="TV")
    assert _orientation_unique_id(entry, er.async_get(hass)) == (
        f"{entry.entry_id}_orientation"
    )


def test_existing_entry_keeps_legacy_unique_id(hass):
    entry = MockConfigEntry(domain=DOMAIN, title="TV")
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    legacy_id = f"{entry.entry_id}_art_orientation"
    registry.async_get_or_create("sensor", DOMAIN, legacy_id, config_entry=entry)

    assert _orientation_unique_id(entry, registry) == legacy_id


def test_existing_mode_independent_id_is_reused(hass):
    entry = MockConfigEntry(domain=DOMAIN, title="TV")
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    new_id = f"{entry.entry_id}_orientation"
    registry.async_get_or_create("sensor", DOMAIN, new_id, config_entry=entry)

    assert _orientation_unique_id(entry, registry) == new_id


def test_legacy_id_wins_if_both_ids_exist(hass, caplog):
    entry = MockConfigEntry(domain=DOMAIN, title="TV")
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    legacy_id = f"{entry.entry_id}_art_orientation"
    new_id = f"{entry.entry_id}_orientation"
    registry.async_get_or_create("sensor", DOMAIN, legacy_id, config_entry=entry)
    registry.async_get_or_create("sensor", DOMAIN, new_id, config_entry=entry)

    assert _orientation_unique_id(entry, registry) == legacy_id
    assert "Both orientation entity IDs are registered" in caplog.text


def test_sensor_uses_selected_unique_id():
    entry = MockConfigEntry(domain=DOMAIN, title="TV")
    sensor = FrameOrientationSensor(None, entry, "TV", "device", "new_id")

    assert sensor.unique_id == "new_id"
