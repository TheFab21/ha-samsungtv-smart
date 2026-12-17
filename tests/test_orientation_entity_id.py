"""Keep the existing orientation entity registry entry."""

from unittest.mock import patch

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.samsungtv_smart.const import DOMAIN
from custom_components.samsungtv_smart.sensor import FrameOrientationSensor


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


def test_orientation_keeps_its_existing_unique_id():
    entry = MockConfigEntry(domain=DOMAIN, title="TV")
    sensor = FrameOrientationSensor(None, entry, "TV", "device")

    assert sensor.unique_id == f"{entry.entry_id}_art_orientation"
