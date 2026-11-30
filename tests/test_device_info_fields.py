"""The base entity's DeviceInfo must be complete without setting keys later.

Home Assistant 2026.12 turned DeviceInfo into a dataclass. Setting a field by
key on an existing DeviceInfo is deprecated and stops working in 2027.12:

    Detected that custom integration 'samsungtv_smart' sets
    `DeviceInfo['sw_version']`; set the attribute instead, which is deprecated
    as device infos are dataclasses

So every field goes into the constructor. Keyword arguments work with both
the old TypedDict and the new dataclass, which keeps the minimum Home
Assistant version unchanged.
"""

from pathlib import Path
import re

from homeassistant.const import CONF_HOST, CONF_ID, CONF_MAC, CONF_NAME
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC

from custom_components.samsungtv_smart.const import (
    CONF_DEVICE_MODEL,
    CONF_DEVICE_NAME,
    CONF_DEVICE_OS,
    DOMAIN,
)
from custom_components.samsungtv_smart.entity import SamsungTVEntity

try:  # Home Assistant 2026.12+: unset dataclass fields hold this sentinel
    from homeassistant.helpers.typing import Undefined as _UNSET
except ImportError:  # older releases: unset TypedDict keys are just missing
    _UNSET = object()

ENTITY = (
    Path(__file__).parents[1] / "custom_components" / "samsungtv_smart" / "entity.py"
).read_text()


def _field(info, key):
    """Read a field from a TypedDict (before 2026.12) or a dataclass (after).

    Unset fields read as None either way.
    """
    if isinstance(info, dict):
        return info.get(key)
    value = getattr(info, key, None)
    return None if value is _UNSET else value


def test_all_fields_reach_the_device_info():
    entity = SamsungTVEntity(
        {
            CONF_HOST: "192.0.2.10",
            CONF_NAME: "The Frame",
            CONF_ID: "tv-uuid",
            CONF_MAC: "aa:bb:cc:dd:ee:ff",
            CONF_DEVICE_MODEL: "QE65LS03D",
            CONF_DEVICE_NAME: "Wohnzimmer",
            CONF_DEVICE_OS: ["Tizen", "9.0"],
        },
        "entry-id",
    )
    info = entity.device_info
    assert _field(info, "identifiers") == {(DOMAIN, "tv-uuid")}
    assert _field(info, "connections") == {
        (CONNECTION_NETWORK_MAC, "aa:bb:cc:dd:ee:ff")
    }
    assert _field(info, "sw_version") == "Tizen, 9.0"
    assert _field(info, "manufacturer") == "Samsung Electronics"
    assert _field(info, "model") == "QE65LS03D (Wohnzimmer)"
    assert _field(info, "name") == "The Frame"


def test_optional_fields_stay_unset():
    entity = SamsungTVEntity({CONF_HOST: "192.0.2.10"}, "entry-id")
    info = entity.device_info
    # Without CONF_ID the entry id is the unique id.
    assert _field(info, "identifiers") == {(DOMAIN, "entry-id")}
    assert _field(info, "connections") is None
    assert _field(info, "sw_version") is None
    assert _field(info, "name") == "192.0.2.10"


def test_no_field_is_set_by_key_after_construction():
    assert not re.search(r"_attr_device_info\[", ENTITY)
