"""The matte selects keep the user's choice while the Frame Art sensor catches up.

Home Assistant re-reads a polled entity right after a service call. The select
reads its matte from the Frame Art sensor, which only sees the new matte on its
next art poll, so the select used to jump back to the old matte for a while.
"""

import asyncio
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock

import pytest


class _Names:
    def __getattr__(self, name):
        return name


pysmartthings = sys.modules.setdefault("pysmartthings", ModuleType("pysmartthings"))
for _name in ("Attribute", "Capability", "Command"):
    if not hasattr(pysmartthings, _name):
        setattr(pysmartthings, _name, _Names())
if not hasattr(pysmartthings, "SmartThings"):
    pysmartthings.SmartThings = object

from custom_components.samsungtv_smart import select as select_module  # noqa: E402

_COLORS = ["black", "warm", "polar", "sage", "burgandy"]
_TYPES = ["none", "modern", "shadowbox"]


def _make(cls, options, sensor_matte, art_api):
    entity = cls.__new__(cls)
    entity.hass = None
    entity._entry = SimpleNamespace(entry_id="e1")
    entity._art_api = art_api
    entity._device_name = "Frame"
    entity._device_unique_id = "uid"
    entity._attr_options = list(options)
    entity._attr_current_option = None
    entity._pending_matte = None
    entity.writes = []
    entity.async_write_ha_state = lambda: entity.writes.append(
        entity._attr_current_option
    )
    entity.sensor = SimpleNamespace(
        state="on", attributes={"current_matte_id": sensor_matte}
    )
    entity._frame_art_sensor_state = lambda: entity.sensor
    entity._art_is_displaying = lambda: False
    return entity


def _art_api(current_matte, fail=False):
    api = SimpleNamespace()
    api.get_current = AsyncMock(
        return_value={"content_id": "SAM-1", "matte_id": current_matte}
    )
    api.change_matte = AsyncMock(
        side_effect=RuntimeError("TV said no") if fail else None
    )
    api.select_image = AsyncMock()
    return api


def test_color_choice_survives_the_post_service_update():
    api = _art_api("shadowbox_sage")
    sel = _make(select_module.SamsungTVMatteColorSelect, _COLORS, "shadowbox_sage", api)
    sel._attr_current_option = "sage"

    asyncio.run(sel.async_select_option("polar"))
    api.change_matte.assert_awaited_once_with(
        content_id="SAM-1", matte_id="shadowbox_polar"
    )
    # Shown at once, before the TV round trip finishes.
    assert sel.writes[0] == "polar"

    # HA's immediate re-read: the sensor still reports the old matte.
    asyncio.run(sel.async_update())
    assert sel._attr_current_option == "polar"

    # The sensor catches up: the pending marker is cleared.
    sel.sensor.attributes["current_matte_id"] = "shadowbox_polar"
    asyncio.run(sel.async_update())
    assert sel._attr_current_option == "polar"
    assert sel._pending_matte is None


def test_type_choice_survives_the_post_service_update():
    api = _art_api("modern_warm")
    sel = _make(select_module.SamsungTVMatteTypeSelect, _TYPES, "modern_warm", api)
    sel._attr_current_option = "modern"

    asyncio.run(sel.async_select_option("shadowbox"))
    asyncio.run(sel.async_update())
    assert sel._attr_current_option == "shadowbox"


def test_sensor_wins_again_after_the_grace_window(monkeypatch):
    api = _art_api("shadowbox_sage")
    sel = _make(select_module.SamsungTVMatteColorSelect, _COLORS, "shadowbox_sage", api)
    sel._attr_current_option = "sage"
    clock = [1000.0]
    monkeypatch.setattr(select_module.time, "monotonic", lambda: clock[0])

    asyncio.run(sel.async_select_option("polar"))
    clock[0] += select_module.MATTE_PENDING_GRACE + 1
    # The TV never reported polar: trust the sensor again.
    asyncio.run(sel.async_update())
    assert sel._attr_current_option == "sage"
    assert sel._pending_matte is None


def test_failed_change_rolls_the_choice_back():
    api = _art_api("shadowbox_sage", fail=True)
    sel = _make(select_module.SamsungTVMatteColorSelect, _COLORS, "shadowbox_sage", api)
    sel._attr_current_option = "sage"

    with pytest.raises(select_module.HomeAssistantError):
        asyncio.run(sel.async_select_option("polar"))
    assert sel.writes == ["polar", "sage"]
    assert sel._attr_current_option == "sage"
    assert sel._pending_matte is None


def test_sensor_change_made_elsewhere_still_syncs():
    api = _art_api("shadowbox_sage")
    sel = _make(
        select_module.SamsungTVMatteColorSelect, _COLORS, "shadowbox_burgandy", api
    )
    sel._attr_current_option = "sage"
    asyncio.run(sel.async_update())
    assert sel._attr_current_option == "burgandy"
