"""A TV started while off still learns PowerState once its remote turns it on (#593).

When Home Assistant starts with a Frame already powered off, the initial REST
device-info read has never succeeded, so ``self._device_info`` stays ``None``.
``_check_status`` previously gated its REST power probe on
``self._get_device_spec("PowerState") is not None`` and fell back to the legacy
WebSocket path — where ``self._ws`` has its art thread disabled in favour of
``art.py`` (or is not connected yet), leaving ``media_player`` stuck ``off``
even after the TV is turned on with its own remote.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from custom_components.samsungtv_smart.api.art import SamsungTVAsyncArt
from custom_components.samsungtv_smart.api.samsungws import ArtModeStatus, SamsungTVWS
from custom_components.samsungtv_smart.const import DATA_ART_API, DEFAULT_APP, DOMAIN
from custom_components.samsungtv_smart.media_player import (
    POWER_PROBE_OFF_TIMEOUT,
    SamsungTVDevice,
)
from homeassistant.components.media_player import MediaPlayerState


def _cold_start_frame(*, ws_connected: bool = True, legacy_art=ArtModeStatus.Unavailable):
    device = object.__new__(SamsungTVDevice)
    device._host = "192.0.2.10"
    device._entry_id = "frame"
    device._state = MediaPlayerState.OFF
    device._started_up = False
    device._auth_method = None
    device._st = None
    device._st_sources_loaded = False
    device._use_mute_check = False
    device._fake_on = None
    device._delayed_set_source = None
    device._end_of_power_off = None
    device._report_art_mode_as_off = True
    device._running_app = DEFAULT_APP
    device._rest_app_list = {}
    device._ip_art_mode = None
    device._device_info = None
    device._device_info_at = None
    device._log = Mock()

    ws = SamsungTVWS(device._host)
    ws.disable_art_thread()
    ws._is_connected = ws_connected
    ws._artmode_status = legacy_art
    device._ws = ws

    device._art_api = SamsungTVAsyncArt(device._host)
    device.hass = SimpleNamespace(
        data={DOMAIN: {device._entry_id: {DATA_ART_API: device._art_api}}},
        config_entries=SimpleNamespace(
            async_get_entry=lambda _: SimpleNamespace(data={}, options={})
        ),
    )
    device._attach_external_audio_listener = Mock()
    device._get_external_entity_status = Mock(return_value=True)
    device._power_off_in_progress = Mock(return_value=False)
    device._get_ip_control_client = Mock(return_value=None)
    device._refresh_quick_settings_sources = AsyncMock()
    device._async_update_rest_app_status = AsyncMock()
    device._update_volume_info = AsyncMock()
    device._get_running_app = Mock()
    device._update_media = AsyncMock()
    return device


@pytest.mark.parametrize(
    ("ws_connected", "legacy_art"),
    [
        (True, ArtModeStatus.Unavailable),
        (False, ArtModeStatus.Unsupported),
    ],
)
async def test_cold_start_off_frame_detects_remote_power_on(ws_connected, legacy_art):
    device = _cold_start_frame(ws_connected=ws_connected, legacy_art=legacy_art)
    answers = [
        None,
        {"device": {"PowerState": "on", "FrameTVSupport": "true"}},
    ]
    rest = SimpleNamespace(async_rest_device_info=AsyncMock(side_effect=answers))
    device._rest_api = rest

    # Poll 1: TV is off at HA startup -> device info unreachable, state stays OFF.
    await device._async_update()
    assert device.state == MediaPlayerState.OFF
    assert device._device_info is None
    assert rest.async_rest_device_info.await_count == 1

    # Poll 2: TV turned on via physical remote -> single REST probe populates
    # device info and transitions media_player to ON immediately.
    await device._async_update()
    assert device.state == MediaPlayerState.ON
    assert device._state == MediaPlayerState.ON
    assert device._device_info == {
        "device": {"PowerState": "on", "FrameTVSupport": "true"}
    }
    assert rest.async_rest_device_info.await_count == 2


async def test_cold_start_probe_uses_short_off_timeout():
    device = _cold_start_frame()
    device._async_load_device_info = AsyncMock(return_value=None)
    device._ws._is_connected = False

    assert await device._check_status() is False
    device._async_load_device_info.assert_awaited_once_with(
        force=True, timeout=POWER_PROBE_OFF_TIMEOUT
    )


async def test_cold_start_standby_reply_caches_spec_for_subsequent_power_on():
    device = _cold_start_frame(ws_connected=True, legacy_art=ArtModeStatus.Unavailable)
    answers = [
        {"device": {"PowerState": "standby", "FrameTVSupport": "true"}},
        {"device": {"PowerState": "on", "FrameTVSupport": "true"}},
    ]
    device._rest_api = SimpleNamespace(
        async_rest_device_info=AsyncMock(side_effect=answers)
    )

    assert await device._check_status() is False
    assert device._get_device_spec("PowerState") == "standby"

    assert await device._check_status() is True
    assert device._get_device_spec("PowerState") == "on"


async def test_tv_without_power_state_is_not_reprobed_once_device_info_loads():
    device = _cold_start_frame(ws_connected=False, legacy_art=ArtModeStatus.Unsupported)
    rest = SimpleNamespace(
        async_rest_device_info=AsyncMock(
            return_value={"device": {"modelName": "UE55H6400"}}
        )
    )
    device._rest_api = rest

    # First check learns the TV's device_info carries no PowerState.
    assert await device._check_status() is False
    assert rest.async_rest_device_info.await_count == 1

    # Subsequent checks while still OFF must not keep hitting REST.
    assert await device._check_status() is False
    assert rest.async_rest_device_info.await_count == 1
