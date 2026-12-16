"""The mute check must not undo a power-on the integration sent (#515).

"Use mute state for power detection" keeps an off TV off when it reconnects
after standby but answers muted (a 2018 set reopening its ports). A TV whose
sound goes through an AVR can stay muted all the time, though: after a real
power-on it was still reported off, and the next turn_on sent KEY_POWER again,
which toggled it off. For a minute after a power-on the integration itself
sent, the check is now skipped: that power-on is real.
"""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from custom_components.samsungtv_smart import media_player as mp
from custom_components.samsungtv_smart.api.samsungws import SamsungTVWS
from homeassistant.components.media_player import MediaPlayerState


def _ws():
    ws = SamsungTVWS("192.0.2.10")
    ws.disable_art_thread()
    return ws


def test_a_fresh_power_on_request_is_seen():
    ws = _ws()
    assert not ws.power_on_requested_within(60)
    ws.set_power_on_request()
    assert ws.power_on_requested_within(60)


def test_a_power_off_request_cancels_it():
    ws = _ws()
    ws.set_power_on_request()
    ws.set_power_off_request()
    assert not ws.power_on_requested_within(60)


def test_an_old_request_has_expired():
    ws = _ws()
    ws.set_power_on_request()
    ws._power_on_requested_time = datetime.now(timezone.utc) - timedelta(seconds=61)
    assert not ws.power_on_requested_within(60)


def _device(ws):
    device = object.__new__(mp.SamsungTVDevice)
    device._host = "192.0.2.10"
    device._entry_id = "tv"
    device._ws = ws
    device._st = None
    device._auth_method = None
    device._state = MediaPlayerState.OFF
    device._started_up = True
    device._use_mute_check = True
    device._fake_on = None
    device._delayed_set_source = None
    device._log = Mock()
    device.entity_id = "media_player.tv"
    device.hass = SimpleNamespace(data={})
    device._attach_external_audio_listener = Mock()
    device._check_status = AsyncMock(return_value=True)
    # The TV answers, and reports muted: sound goes through an AVR.
    device._upnp = SimpleNamespace(async_get_mute=AsyncMock(return_value=True))
    device._power_off_in_progress = Mock(return_value=False)
    device._refresh_quick_settings_sources = AsyncMock()
    device._async_load_device_info = AsyncMock()
    device._async_update_rest_app_status = AsyncMock()
    device._update_volume_info = AsyncMock()
    device._get_running_app = Mock()
    device._update_media = AsyncMock()
    return device


async def test_a_muted_reconnection_still_reads_off():
    device = _device(_ws())
    await device._async_update()
    assert device._state == MediaPlayerState.OFF
    device._upnp.async_get_mute.assert_awaited()


async def test_a_power_on_the_integration_sent_is_trusted_while_muted():
    ws = _ws()
    ws.set_power_on_request()
    device = _device(ws)
    await device._async_update()
    assert device._state == MediaPlayerState.ON
    device._upnp.async_get_mute.assert_not_awaited()


@pytest.mark.parametrize("cancel", ["power_off", "expired"])
async def test_the_grace_ends(cancel):
    ws = _ws()
    ws.set_power_on_request()
    if cancel == "power_off":
        ws.set_power_off_request()
    else:
        ws._power_on_requested_time -= timedelta(seconds=mp.MUTE_CHECK_POWER_ON_GRACE)
    device = _device(ws)
    await device._async_update()
    assert device._state == MediaPlayerState.OFF
