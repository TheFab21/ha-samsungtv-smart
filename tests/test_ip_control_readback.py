"""IP Control state is read back shortly after a command."""

from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.samsungtv_smart.const import (
    DATA_IP_CONTROL_STATE_COORDINATOR,
    DOMAIN,
)
from custom_components.samsungtv_smart.media_player import (
    IP_CONTROL_READBACK_DELAYS,
    SamsungTVDevice,
)
from homeassistant.components.media_player import MediaPlayerState
from homeassistant.util import dt as dt_util

ENTRY_ID = "entry-readback"


@pytest.fixture
def coordinator():
    coord = MagicMock()
    coord.async_request_refresh = AsyncMock()
    return coord


@pytest.fixture
def device(hass, coordinator):
    hass.data.setdefault(DOMAIN, {})[ENTRY_ID] = {
        DATA_IP_CONTROL_STATE_COORDINATOR: coordinator
    }
    entity = object.__new__(SamsungTVDevice)
    entity.hass = hass
    entity.entity_id = "media_player.test_tv"
    entity._entry_id = ENTRY_ID
    entity._state = MediaPlayerState.ON
    entity._ip_readback_unsubs = []
    entity._get_ip_control_client = MagicMock(return_value=object())
    entity.async_write_ha_state = MagicMock()
    yield entity
    entity._cancel_ip_state_readback()


async def _advance(hass, seconds):
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done()


async def test_command_reads_state_back_after_one_and_three_seconds(
    hass, device, coordinator
):
    assert IP_CONTROL_READBACK_DELAYS == (1.0, 3.0)
    device._async_select_source = AsyncMock()

    await device.async_select_source("CINEMA 60")
    coordinator.async_request_refresh.assert_not_awaited()

    await _advance(hass, 1.1)
    assert coordinator.async_request_refresh.await_count == 1
    device.async_write_ha_state.assert_called_once()

    await _advance(hass, 3.1)
    assert coordinator.async_request_refresh.await_count == 2
    assert device.async_write_ha_state.call_count == 2


async def test_burst_of_commands_keeps_only_the_last_read_backs(
    hass, device, coordinator
):
    device._async_mute_volume = AsyncMock()
    device._async_set_volume_level = AsyncMock()

    await device.async_mute_volume(True)
    await device.async_set_volume_level(0.3)
    assert len(device._ip_readback_unsubs) == len(IP_CONTROL_READBACK_DELAYS)

    await _advance(hass, 3.1)
    assert coordinator.async_request_refresh.await_count == 2


async def test_no_read_back_while_the_tv_is_off(hass, device, coordinator):
    device._state = MediaPlayerState.OFF
    device._async_select_source = AsyncMock()

    await device.async_select_source("CINEMA 60")
    await _advance(hass, 3.1)

    coordinator.async_request_refresh.assert_not_awaited()
    assert device._ip_readback_unsubs == []


async def test_no_read_back_without_ip_control(hass, device, coordinator):
    device._get_ip_control_client = MagicMock(return_value=None)
    device._async_select_source = AsyncMock()

    await device.async_select_source("CINEMA 60")
    await _advance(hass, 3.1)

    coordinator.async_request_refresh.assert_not_awaited()


async def test_removal_cancels_pending_read_backs(hass, device, coordinator):
    device._async_select_source = AsyncMock()
    await device.async_select_source("CINEMA 60")

    device._cancel_ip_state_readback()
    await _advance(hass, 3.1)

    coordinator.async_request_refresh.assert_not_awaited()


async def test_state_coordinator_allows_requested_refreshes_one_second_apart(hass):
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.samsungtv_smart.sensor import (
        IP_CONTROL_REQUEST_REFRESH_COOLDOWN,
        IPControlStateCoordinator,
    )

    entry = MockConfigEntry(domain=DOMAIN, data={"host": "192.0.2.10"})
    entry.add_to_hass(hass)
    coordinator = IPControlStateCoordinator(hass, entry, "192.0.2.10")

    assert IP_CONTROL_REQUEST_REFRESH_COOLDOWN == 1.0
    assert coordinator._debounced_refresh.cooldown == 1.0
    assert coordinator._debounced_refresh.immediate is True
    await coordinator.async_shutdown()


class _QuickSettings:
    """Minimal stand-in for the quick-settings channel's listener API."""

    def __init__(self):
        self.listeners = []

    def add_listener(self, listener):
        self.listeners.append(listener)

        def remove():
            if listener in self.listeners:
                self.listeners.remove(listener)

        return remove

    def push(self):
        for listener in list(self.listeners):
            listener()


async def test_quick_settings_push_reads_ip_control_back(hass, device, coordinator):
    from custom_components.samsungtv_smart.const import DATA_MOBILEBFF

    channel = _QuickSettings()
    hass.data[DOMAIN][ENTRY_ID][DATA_MOBILEBFF] = channel

    device._attach_quick_settings_readback()
    device._attach_quick_settings_readback()
    assert len(channel.listeners) == 1

    channel.push()
    await _advance(hass, 1.1)
    assert coordinator.async_request_refresh.await_count == 1
    device.async_write_ha_state.assert_called_once()


async def test_quick_settings_push_while_off_reads_nothing(hass, device, coordinator):
    from custom_components.samsungtv_smart.const import DATA_MOBILEBFF

    channel = _QuickSettings()
    hass.data[DOMAIN][ENTRY_ID][DATA_MOBILEBFF] = channel
    device._attach_quick_settings_readback()
    device._state = MediaPlayerState.OFF

    channel.push()
    await _advance(hass, 3.1)
    coordinator.async_request_refresh.assert_not_awaited()


async def test_new_quick_settings_client_replaces_the_old_listener(hass, device):
    from custom_components.samsungtv_smart.const import DATA_MOBILEBFF

    old, new = _QuickSettings(), _QuickSettings()
    hass.data[DOMAIN][ENTRY_ID][DATA_MOBILEBFF] = old
    device._attach_quick_settings_readback()
    hass.data[DOMAIN][ENTRY_ID][DATA_MOBILEBFF] = new
    device._attach_quick_settings_readback()

    assert old.listeners == []
    assert len(new.listeners) == 1
    device._qs_readback_unsub()
