"""Migrate the Art orientation entity to its general TV orientation ID."""

from homeassistant.helpers import area_registry as ar, entity_registry as er
from homeassistant.helpers.entity_registry import RegistryEntryDisabler
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.samsungtv_smart import async_migrate_entry
from custom_components.samsungtv_smart.const import DOMAIN


async def test_migration_preserves_entity_registry_customisations(hass):
    entry = MockConfigEntry(domain=DOMAIN, title="TV", version=1, minor_version=1)
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    old = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{entry.entry_id}_art_orientation",
        config_entry=entry,
    )
    area = ar.async_get(hass).async_create("Living Room")
    registry.async_update_entity(
        old.entity_id,
        area_id=area.id,
        name="Panel direction",
        disabled_by=RegistryEntryDisabler.USER,
    )

    await async_migrate_entry(hass, entry)

    migrated = registry.async_get(old.entity_id)
    assert migrated.unique_id == f"{entry.entry_id}_orientation"
    assert migrated.entity_id == old.entity_id
    assert migrated.area_id == area.id
    assert migrated.name == "Panel direction"
    assert migrated.disabled_by is RegistryEntryDisabler.USER
    assert entry.minor_version == 2


async def test_migration_skips_existing_new_unique_id(hass):
    entry = MockConfigEntry(domain=DOMAIN, title="TV", version=1, minor_version=1)
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    old = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{entry.entry_id}_art_orientation",
        config_entry=entry,
    )
    new = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{entry.entry_id}_orientation",
        config_entry=entry,
    )

    await async_migrate_entry(hass, entry)

    assert registry.async_get(old.entity_id).unique_id.endswith("_art_orientation")
    assert registry.async_get(new.entity_id).unique_id.endswith("_orientation")
    assert entry.minor_version == 2
