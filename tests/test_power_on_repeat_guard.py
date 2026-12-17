"""A second power-on while the first is under way sends no power key (#515).

A script ran media_player.turn_on, then select_source. The TV was booting but
not read as on yet, so select_source powered it on again: a second KEY_POWER,
which on a 2018 set toggles power, switched the TV back off. Whether a status
read landed between the two calls decided the outcome, so it looked random.
A power-on requested in the last POWER_ON_REPEAT_GUARD seconds is now taken as
still under way, and the source is applied once the TV is on.
"""

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, PropertyMock, patch

from custom_components.samsungtv_smart import media_player as mp
from custom_components.samsungtv_smart.api.samsungws import ArtModeStatus, SamsungTVWS
from homeassistant.components.media_player import MediaPlayerState

Device = mp.SamsungTVDevice


def _ws():
    ws = SamsungTVWS("192.0.2.10")
    ws.disable_art_thread()
    return ws


def test_a_fresh_request_is_pending():
    ws = _ws()
    assert not ws.power_on_requested_within(30)
    ws.set_power_on_request()
    assert ws.power_on_requested_within(30)


def test_a_power_off_request_clears_it():
    ws = _ws()
    ws.set_power_on_request()
    ws.set_power_off_request()
    assert not ws.power_on_requested_within(30)


def test_an_old_request_has_expired():
    ws = _ws()
    ws.set_power_on_request()
    ws._power_on_requested_time = datetime.now(timezone.utc) - timedelta(seconds=31)
    assert not ws.power_on_requested_within(30)


def _device(pending):
    device = object.__new__(Device)
    device._host = "192.0.2.10"
    device._log = MagicMock()
    device._report_art_mode_as_off = False
    device._state = MediaPlayerState.OFF
    device._ws = MagicMock()
    device._ws.artmode_status = ArtModeStatus.Unsupported
    device._ws.auth_blocked = False
    device._ws.is_connected = True
    device._ws.power_on_requested_within = MagicMock(return_value=pending)
    device.async_send_command = AsyncMock(return_value=True)
    device._get_option = MagicMock(return_value=mp.PowerOnMethod.WOL.value)
    device._st = None
    device._delayed_set_source = None
    return device


def _power_on(device):
    with patch.object(
        Device, "state", new_callable=PropertyMock, return_value=MediaPlayerState.OFF
    ):
        return asyncio.run(device._async_power_on())


def test_a_power_on_under_way_sends_no_second_power_key():
    device = _device(pending=True)
    assert _power_on(device) is True
    device.async_send_command.assert_not_awaited()


def test_without_one_the_power_key_is_sent():
    device = _device(pending=False)
    assert _power_on(device) is True
    device.async_send_command.assert_awaited_once_with("KEY_POWER")


def test_select_source_during_boot_keeps_the_source_for_later():
    device = _device(pending=True)
    device._rest_app_last_poll = None
    device._async_switch_entity = AsyncMock()
    with patch.object(
        Device, "state", new_callable=PropertyMock, return_value=MediaPlayerState.OFF
    ):
        asyncio.run(device._async_select_source("HDMI 3"))
    device.async_send_command.assert_not_awaited()
    assert device._delayed_set_source == "HDMI 3"
