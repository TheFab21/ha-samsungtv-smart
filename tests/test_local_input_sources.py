"""The TV's own inputs as sources, when nothing else names them.

Measured on a 2023 S90C (QE65S90C, 23_PTM_QD_T09, firmware 0090-2220.4), local
only (no SmartThings), Source list option empty, IP Control paired:

* ``get.extsources`` listed TV, HDMI2 titled "PC" and HDMI4 titled "Apple TV"
  (``s/source.layer.hdmi@HDMI4/0``, the current one). HDMI1 and HDMI3 had
  nothing connected and were not listed;
* the media player offered ``TV``, ``HDMI`` and the home-screen apps, one of
  which is also titled "Apple TV". No "PC", and the only "Apple TV" was the
  app: a name outside the Source list falls through to the app list, so
  selecting it opened the app, never the box on HDMI4;
* the current source read "Apple TV" all the same, taken from the input's
  title, with ``getTVStates.inputSource`` at ``HDMI4``;
* ``inputSourceControl`` set and read back ``HDMI3`` and ``HDMI4``.
"""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.samsungtv_smart import media_player as mp
from custom_components.samsungtv_smart.api import mobilebff as bff
from custom_components.samsungtv_smart.api.samsungws import ArtModeStatus
from custom_components.samsungtv_smart.const import (
    DATA_MOBILEBFF,
    DEFAULT_SOURCE_LIST,
    DOMAIN,
)

TV = {"sourceId": "s/source.layer.tv@TV", "title": "TV", "currentSource": "false"}
PC = {
    "sourceId": "s/source.layer.hdmi@HDMI2",
    "title": "PC",
    "powerState": "2",
    "currentSource": "false",
}
APPLE_TV_BOX = {
    "sourceId": "s/source.layer.hdmi@HDMI4/0",
    "title": "Apple TV",
    "powerState": "1",
    "currentSource": "true",
}
S90C_SOURCES = [TV, PC, APPLE_TV_BOX]

# The app titles the TV listed, in its order. The ids are placeholders: only
# the titles were recorded.
S90C_APPS = {
    title: f"app-{index}"
    for index, title in enumerate(
        [
            "SmartThings",
            "Plex",
            "YouTube",
            "Netflix",
            "Prime Video",
            "BBC iPlayer",
            "ITVX - fresh, free streaming.",
            "Disney+",
            "Apple TV",
            "NOW",
            "Channel 4",
            "Amazon Alexa",
            "Internet",
            "5",
        ]
    )
}
BOX = "Apple TV (HDMI4)"


def _msg(kind, response):
    data = {"version": "0.2", "id": kind, "seqId": None, "response": response}
    return {"event": bff.EVENT, "data": json.dumps(data)}


class _FakeWS:
    closed = False


class _Log:
    def debug(self, *args):
        pass

    info = warning = error = debug


def _client(sources=None, *, apps_known=True):
    client = bff.SamsungMobileBFF(None, "192.0.2.1", "t", lambda: True)
    client._ws = _FakeWS()
    if apps_known:
        # The home-screen apps, from this connection or the on-disk cache.
        client.apps = tuple(
            bff.AppTile(tile_id=f"d/webapp@{app_id}", title=title)
            for title, app_id in S90C_APPS.items()
        )
    client._handle(_msg("get.extsources", S90C_SOURCES if sources is None else sources))
    client.launched = []

    async def launch(source_id):
        client.launched.append(source_id)
        return True

    client.async_launch_source = launch
    return client


def _device(client, *, source_list=None, apps=S90C_APPS, ip_control=None):
    """A powered-on TV: local only and no Source list unless one is given."""
    device = object.__new__(mp.SamsungTVDevice)
    device._log = _Log()
    device._entry_id = "e1"
    device.hass = SimpleNamespace(data={DOMAIN: {"e1": {DATA_MOBILEBFF: client}}})
    device._st = None
    device._ws = SimpleNamespace(
        artmode_status=ArtModeStatus.Unsupported, installed_app={}
    )
    device._device_info = {"device": {"FrameTVSupport": "false"}}
    device._source_list = dict(source_list or DEFAULT_SOURCE_LIST)
    device._default_source_used = source_list is None
    device._app_list = dict(apps)
    device._app_list_st = dict(apps)
    device._channel_list = {}
    device._dump_apps = False
    device._get_option = lambda key, default=None: default
    device._state = mp.MediaPlayerState.ON
    device._report_art_mode_as_off = False
    device._power_off_in_progress = lambda: False
    device._running_app = mp.DEFAULT_APP
    device._source = None
    device._pending_source = None
    device._ip_input_source_supported = None
    device._get_ip_control_client = lambda: ip_control
    device._get_ip_control_input_source = lambda: None
    device._async_wake_for_source_switch = AsyncMock()
    device._note_source_switch = MagicMock()
    device._async_launch_app = AsyncMock()
    device._async_send_keys = AsyncMock(return_value=True)
    device._update_media = AsyncMock()
    device.async_write_ha_state = MagicMock()
    return device


def _select(device, source):
    # As Home Assistant does: the state, and with it the source list, has been
    # written before anyone can pick from it.
    assert device.source_list
    asyncio.run(device._async_select_source(source, assume_on=True))


# --- what is offered -----------------------------------------------------------


def test_each_input_the_tv_lists_is_offered_under_its_own_name():
    device = _device(_client())
    assert device.source_list == ["TV", "HDMI", "PC", BOX, *S90C_APPS]


def test_an_input_keeps_the_tvs_name_when_no_app_shares_it():
    apps = {name: app for name, app in S90C_APPS.items() if name != "Apple TV"}
    device = _device(_client(), apps=apps)
    assert device.source_list == ["TV", "HDMI", "PC", "Apple TV", *apps]


def test_no_input_is_offered_until_the_tvs_apps_are_known():
    """get.extsources is answered before get.apptiles: a name must not change.

    With the apps unknown, "Apple TV" would be the input on HDMI4, and become
    the app (the input then "Apple TV (HDMI4)") once the apps arrive.
    """
    client = _client(apps_known=False)
    device = _device(client)
    assert device.source_list == ["TV", "HDMI", *S90C_APPS]
    client.apps = _client().apps
    assert device.source_list == ["TV", "HDMI", "PC", BOX, *S90C_APPS]


def test_the_client_yields_only_the_hdmi_inputs_by_title_and_short_id():
    assert _client().hdmi_inputs() == (("PC", "HDMI2"), ("Apple TV", "HDMI4"))


def test_two_inputs_with_one_title_are_both_offered():
    twin = {**PC, "sourceId": "s/source.layer.hdmi@HDMI3"}
    device = _device(_client([TV, PC, twin]), apps={})
    assert device.source_list == ["TV", "HDMI", "PC", "PC (HDMI3)"]


def test_an_unplugged_input_goes_and_a_new_one_appears_without_a_reload():
    client = _client()
    device = _device(client)
    assert "PC" in device.source_list
    client._handle(_msg("get.extsources", [TV, APPLE_TV_BOX]))
    assert device.source_list == ["TV", "HDMI", BOX, *S90C_APPS]
    console = {"sourceId": "s/source.layer.hdmi@HDMI1", "title": "Console"}
    client._handle(_msg("get.extsources", [TV, console, APPLE_TV_BOX]))
    assert device.source_list == ["TV", "HDMI", "Console", BOX, *S90C_APPS]


def test_the_inputs_stay_offered_while_the_channel_is_closed():
    # The client forgets its inputs when the channel drops (TV in standby).
    client = _client()
    device = _device(client)
    offered = device.source_list
    client._clear()
    client._ws = None
    assert device.source_list == offered
    # Reopened, the list not yet answered.
    client._ws = _FakeWS()
    assert device.source_list == offered


def _frame(client, **kwargs):
    device = _device(client, **kwargs)
    device._device_info = {"device": {"FrameTVSupport": "true"}}
    device._ws.artmode_status = ArtModeStatus.Off
    return device


# A 2026 Frame (GQ55LS03HAUXZG, 26_PTM_FTV, firmware T-PTMHDEUC-0100-1245.5),
# one console on HDMI4: listed as "PC", then under the name typed in on the TV.
FRAME_HDMI4 = {
    "sourceId": "s/source.layer.hdmi@HDMI4",
    "title": "PC",
    "powerState": "1",
    "currentSource": "true",
}


def test_a_frame_offers_its_inputs_and_follows_a_rename_on_the_tv():
    client = _client([TV, FRAME_HDMI4])
    device = _frame(client, apps={})
    assert device.source_list == ["TV", "HDMI", "PC"]
    assert device.source == "PC"
    renamed = {**FRAME_HDMI4, "title": "Game Console"}
    client._handle(_msg("get.extsources", [TV, renamed]))
    assert device.source_list == ["TV", "HDMI", "Game Console"]
    assert device.source == "Game Console"


def test_a_frame_input_renamed_through_cec_stays_selectable():
    # A Frame 2024 renames HDMI3 as its receiver comes on ("CINEMA 60" before).
    title = "Périphérique externe avec CINEMA 60"
    hdmi3 = {"sourceId": "s/source.layer.hdmi@HDMI3", "currentSource": "true"}
    client = _client([TV, {**hdmi3, "title": "CINEMA 60"}])
    device = _frame(client, apps={})
    assert device.source_list == ["TV", "HDMI", "CINEMA 60"]
    client._handle(_msg("get.extsources", [TV, {**hdmi3, "title": title}]))
    assert device.source_list == ["TV", "HDMI", title]
    assert device.source == title
    _select(device, title)
    assert client.launched == ["s/source.layer.hdmi@HDMI3"]
    # The old name is gone; the port id selects the input whatever its title.
    _select(device, "CINEMA 60")
    assert client.launched == ["s/source.layer.hdmi@HDMI3"]
    _select(device, "HDMI3")
    assert client.launched == ["s/source.layer.hdmi@HDMI3"] * 2


# --- selecting -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("source", "source_id"),
    [("PC", "s/source.layer.hdmi@HDMI2"), (BOX, "s/source.layer.hdmi@HDMI4/0")],
)
def test_selecting_an_input_switches_the_tv_to_it(source, source_id):
    client = _client()
    device = _device(client)
    assert source in device.source_list
    _select(device, source)
    assert client.launched == [source_id]
    device._async_launch_app.assert_not_awaited()
    assert device.source == source


def test_the_app_sharing_an_inputs_title_still_opens_the_app():
    client = _client()
    device = _device(client)
    _select(device, "Apple TV")
    device._async_launch_app.assert_awaited_once_with(S90C_APPS["Apple TV"])
    assert client.launched == []
    assert device.source == "Apple TV"


def test_a_refused_quick_settings_switch_goes_over_ip_control_when_paired():
    client = _client()
    client.async_launch_source = AsyncMock(return_value=False)
    device = _device(client, ip_control=object())
    _select(device, "PC")
    device._async_send_keys.assert_awaited_once_with("IP_HDMI2")


def test_without_ip_control_the_fallback_is_the_remote_key():
    client = _client()
    client.async_launch_source = AsyncMock(return_value=False)
    device = _device(client)
    _select(device, "PC")
    device._async_send_keys.assert_awaited_once_with("KEY_HDMI2")
    # Nor when the TV has already answered that it has no inputSourceControl.
    device = _device(client, ip_control=object())
    device._ip_input_source_supported = False
    _select(device, "PC")
    device._async_send_keys.assert_awaited_once_with("KEY_HDMI2")


# --- what is shown as current ----------------------------------------------------


def test_the_current_source_names_the_input_and_is_one_of_those_offered():
    # No IP Control: the quick-settings list marks HDMI4 as current.
    device = _device(_client())
    assert device.source == BOX
    assert device.source in device.source_list


@pytest.mark.parametrize(("ip_input", "expected"), [("HDMI4", BOX), ("HDMI2", "PC")])
def test_the_ip_control_input_maps_to_the_same_names(ip_input, expected):
    device = _device(_client(), ip_control=object())
    device._get_ip_control_input_source = lambda: ip_input
    assert device.source == expected
    assert device.source in device.source_list


def test_the_app_on_screen_is_still_shown_as_the_app():
    device = _device(_client())
    device._running_app = "Apple TV"
    assert device.source == "Apple TV"
    assert device.source in device.source_list


# --- who sees no change ----------------------------------------------------------


def test_a_configured_source_list_is_all_that_is_offered():
    configured = {"Telly": "KEY_TV", "Box": "IP_HDMI4"}
    client = _client()
    device = _device(client, source_list=configured)
    assert device.source_list == ["Telly", "Box", *S90C_APPS]
    assert device.source == "Box"
    assert device._source_list == configured
    _select(device, "Apple TV")
    device._async_launch_app.assert_awaited_once_with(S90C_APPS["Apple TV"])


def test_a_tv_with_smartthings_configured_keeps_its_list():
    device = _device(_client())
    device._st = SimpleNamespace(
        source_list=None, state=mp.STStatus.STATE_OFF, source=None
    )
    assert device.source_list == ["TV", "HDMI", *S90C_APPS]
    assert device._source_list == DEFAULT_SOURCE_LIST


def test_a_tv_listing_no_inputs_keeps_the_default_list():
    # A Frame 2023 answers get.extsources with an empty list.
    device = _device(_client([]), apps={})
    assert device.source_list == ["TV", "HDMI"]


# --- keeping the list fresh ------------------------------------------------------


def _polled(monkeypatch, device, client):
    clock = {"now": 1000.0}
    monkeypatch.setattr(mp, "time", SimpleNamespace(monotonic=lambda: clock["now"]))
    client.async_refresh_sources = AsyncMock()
    return clock


def test_the_offered_inputs_are_re_read_even_when_ip_control_names_the_input(
    monkeypatch,
):
    # Otherwise a device plugged in or unplugged would only show at a reload:
    # IP Control names the active input, not the ones that exist.
    client = _client()
    device = _device(client, ip_control=object())
    device._get_ip_control_input_source = lambda: "HDMI4"
    clock = _polled(monkeypatch, device, client)
    asyncio.run(device._refresh_quick_settings_sources())
    assert client.async_refresh_sources.await_count == 1
    device._running_app = "Netflix"
    clock["now"] += mp.DEFAULT_IP_CONTROL_POLL_INTERVAL
    asyncio.run(device._refresh_quick_settings_sources())
    assert client.async_refresh_sources.await_count == 2


def test_a_configured_list_is_still_not_re_read_while_ip_control_names_the_input(
    monkeypatch,
):
    client = _client()
    device = _device(client, source_list={"Box": "IP_HDMI4"}, ip_control=object())
    device._get_ip_control_input_source = lambda: "HDMI4"
    _polled(monkeypatch, device, client)
    asyncio.run(device._refresh_quick_settings_sources())
    client.async_refresh_sources.assert_not_awaited()
