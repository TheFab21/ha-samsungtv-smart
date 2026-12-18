"""Speaker output select with several external audio devices.

Measured on a 2023 S90C (QE65S90C, 23_PTM_QD_T09, T-PTMCDEUC-0090-2220.4), a
soundbar on HDMI-eARC, Dec 2026:

* ``speakerSelectControl`` answered ``{"speakerSelect": "External"}`` and
  ``getTVStates.speakerSelect`` ``"external"``: neither says which device;
* ``externalSpeakerControl`` listed three devices, Q-Symphony
  (``QSYM-RECEIVER``), Q-Series Soundbar(HDMI-eARC) (``RCV-1``) and
  Soundbar (Wi-Fi) (``NET-1``), so "External" could not be resolved to the
  only device listed and the select's state was unknown;
* the quick-settings layer ``s/setting.layer.soundoutput`` has one element,
  title "Sound Output", whose ``subTitle`` was
  "Q-Series Soundbar(HDMI-eARC)": the ``deviceName`` of the device in use,
  to the letter. The tiles under it (TV Speaker, Q-Symphony, Q-Series
  Soundbar(HDMI-eARC)) all carried ``is_selected: "false"``, so only the
  ``subTitle`` names the output in use.
"""

import json
from types import SimpleNamespace

import pytest

from custom_components.samsungtv_smart.api import mobilebff as bff
from custom_components.samsungtv_smart.const import DATA_MOBILEBFF, DOMAIN

from .test_shared_ip_selects import setup_select  # noqa: F401

SOUNDBAR = "Q-Series Soundbar(HDMI-eARC)"
QSYMPHONY = "Q-Symphony"
S90C_DEVICES = [
    {"deviceName": QSYMPHONY, "deviceId": "QSYM-RECEIVER"},
    {"deviceName": SOUNDBAR, "deviceId": "RCV-1"},
    {"deviceName": "Soundbar (Wi-Fi)", "deviceId": "NET-1"},
]


def _sound_output_layer(in_use):
    """The S90C's sound output layer; ``in_use`` is the element's subTitle."""
    layer_id = "s/setting.layer.soundoutput"
    return {
        "id": layer_id,
        "elements": [
            {
                "id": layer_id,
                "title": "Sound Output",
                "subTitle": in_use,
                "actionType": "list",
            }
        ],
        "child": [
            {
                "id": "s/setting.layer.soundoutputlayer",
                "child": [
                    {
                        "id": f"s/setting.layer.soundoutputtile@{index}",
                        "elements": [{"title": title, "is_selected": "false"}],
                    }
                    for index, title in enumerate(("TV Speaker", QSYMPHONY, SOUNDBAR))
                ],
            }
        ],
    }


def _msg(kind, response):
    data = {"version": "0.2", "id": kind, "seqId": None, "response": response}
    return {"event": bff.EVENT, "data": json.dumps(data)}


def _settings(in_use):
    return _msg("get.settings.data", [_sound_output_layer(in_use)])


def _pushed(in_use):
    return _msg(
        "event.setting.update", {"updateElement": [_sound_output_layer(in_use)]}
    )


def _client():
    client = bff.SamsungMobileBFF(None, "192.0.2.1", "t", lambda: True)
    client._ws = SimpleNamespace(closed=False)
    return client


# --- the quick-settings channel ---------------------------------------------


def test_the_channel_names_the_sound_output_in_use():
    client = _client()
    assert client.sound_output is None
    client._handle(_settings(SOUNDBAR))
    assert client.sound_output == SOUNDBAR


def test_a_pushed_change_of_sound_output_reaches_the_listeners():
    client = _client()
    client._handle(_settings(SOUNDBAR))
    seen = []
    client.add_listener(lambda: seen.append(client.sound_output))
    # The tiles are the same before and after: only the subTitle moved.
    client._handle(_pushed(QSYMPHONY))
    assert seen == [QSYMPHONY]


def test_a_full_read_without_the_layer_forgets_the_sound_output():
    client = _client()
    client._handle(_settings(SOUNDBAR))
    client._handle(_msg("get.settings.data", []))
    assert client.sound_output is None


def test_a_lost_connection_forgets_the_sound_output():
    client = _client()
    client._handle(_settings(SOUNDBAR))
    seen = []
    client.add_listener(lambda: seen.append(client.sound_output))
    client._clear()
    assert seen == [None]


# --- the speaker output select ----------------------------------------------


async def _s90c_select(env, in_use=SOUNDBAR, channel=True):
    """The select on an S90C reporting External with its three devices."""
    client = None
    if channel:
        client = _client()
        if in_use is not None:
            client._handle(_settings(in_use))
        env.hass.data[DOMAIN][env.entry.entry_id][DATA_MOBILEBFF] = client
    entity, ip = await env.create("speaker")
    ip.async_get_speaker_select.return_value = "External"
    ip.async_get_external_speakers.return_value = list(S90C_DEVICES)
    await entity.async_update()
    entity.async_write_ha_state.reset_mock()
    return entity, ip, client


async def test_external_is_the_device_the_channel_names(setup_select):  # noqa: F811
    entity, _, _ = await _s90c_select(setup_select)
    assert entity.options == [
        "Internal",
        "AudioOut/Optical",
        QSYMPHONY,
        SOUNDBAR,
        "Soundbar (Wi-Fi)",
    ]
    assert entity.available
    assert entity.current_option == SOUNDBAR
    assert entity.state == SOUNDBAR


async def test_shared_status_keeps_the_named_device(setup_select):  # noqa: F811
    env = setup_select
    entity, ip, _ = await _s90c_select(env)
    reads = ip.async_get_speaker_select.await_count
    for _ in range(6):
        env.clock[0] += 10
        env.coordinator.emit(speakerSelect="external")
    assert entity.current_option == SOUNDBAR
    # The shared poll is enough: no speakerSelectControl read of its own.
    assert ip.async_get_speaker_select.await_count == reads


async def test_a_pushed_output_shows_without_a_poll(setup_select):  # noqa: F811
    entity, ip, client = await _s90c_select(setup_select)
    calls = len(ip.mock_calls)
    client._handle(_pushed(QSYMPHONY))
    assert entity.current_option == QSYMPHONY
    assert entity.state == QSYMPHONY
    entity.async_write_ha_state.assert_called_once()
    assert len(ip.mock_calls) == calls


async def test_a_pushed_output_shows_after_the_tv_speaker(setup_select):  # noqa: F811
    """Switched with the remote from the TV speaker to the soundbar."""
    env = setup_select
    entity, _, client = await _s90c_select(env, in_use="TV Speaker")
    env.clock[0] += 10
    env.coordinator.emit(speakerSelect="internal")
    assert entity.current_option == "Internal"
    client._handle(_pushed(SOUNDBAR))
    assert entity.current_option == SOUNDBAR


async def test_without_the_channel_external_stays_unresolved(
    setup_select,  # noqa: F811
):
    entity, _, _ = await _s90c_select(setup_select, channel=False)
    assert entity.current_option == "External"
    assert entity.state is None  # never a state that is not an option


@pytest.mark.parametrize("in_use", [None, "TV Speaker", "", "Some other device"])
async def test_a_name_that_is_no_listed_device_resolves_nothing(
    setup_select, in_use  # noqa: F811
):
    entity, _, client = await _s90c_select(setup_select, in_use=in_use)
    assert entity.current_option == "External"
    assert entity.state is None
    client._handle(_pushed("Yet another device"))
    assert entity.current_option == "External"
    assert entity.state is None


@pytest.mark.parametrize(
    ("reported", "option"),
    [("internal", "Internal"), ("AudioOut/Optical", "AudioOut/Optical")],
)
async def test_tv_speaker_and_optical_show_whatever_the_channel_says(
    setup_select, reported, option  # noqa: F811
):
    env = setup_select
    entity, ip, _ = await _s90c_select(env)
    ip.async_get_speaker_select.return_value = reported
    await entity.async_update()
    assert entity.current_option == option
    env.clock[0] += 10
    env.coordinator.emit(speakerSelect=reported)
    assert entity.current_option == option
    assert entity.state == option


async def test_one_external_device_needs_no_name(setup_select):  # noqa: F811
    env = setup_select
    entity, ip, _ = await _s90c_select(env, in_use="TV Speaker")
    ip.async_get_external_speakers.return_value = [S90C_DEVICES[1]]
    await entity.async_update()
    assert entity.current_option == SOUNDBAR


async def test_a_switch_from_ha_shows_before_the_channel_follows(
    setup_select,  # noqa: F811
):
    """The channel still names the old output when the next poll arrives."""
    env = setup_select
    entity, ip, client = await _s90c_select(env)
    await entity.async_select_option(QSYMPHONY)
    ip.async_set_external_speaker.assert_awaited_once_with(QSYMPHONY, "QSYM-RECEIVER")
    assert entity.current_option == QSYMPHONY
    env.clock[0] += 10
    env.coordinator.emit(speakerSelect="external")
    assert entity.current_option == QSYMPHONY
    # Once the channel has followed, it is the source again.
    client._handle(_pushed(QSYMPHONY))
    client._handle(_pushed(SOUNDBAR))
    assert entity.current_option == SOUNDBAR


async def test_removal_stops_listening_to_the_channel(setup_select):  # noqa: F811
    entity, _, client = await _s90c_select(setup_select)
    await entity.async_will_remove_from_hass()
    assert client._listeners == []


# --- a name that is never pushed ---------------------------------------------
#
# That this TV pushes event.setting.update for the sound output layer is not
# measured (a Frame 2024 does for the settings that were), so the name is read
# again on the select's discovery cadence while it has to resolve "External".


def _answering(client, in_use):
    """Make the channel answer get.settings.data with ``in_use`` named."""
    asked = []

    async def request(request, params=None, timeout=5):
        asked.append(request)
        client._handle(_settings(in_use[0]))
        return {"response": []}

    client._request = request
    return asked


async def test_the_channel_can_be_asked_for_its_settings_again():
    client = _client()
    in_use = [SOUNDBAR]
    asked = _answering(client, in_use)
    assert await client.async_read_settings()
    assert asked == ["get.settings.data"]
    assert client.sound_output == SOUNDBAR


async def test_a_read_with_no_answer_is_reported_as_none():
    client = _client()

    async def request(request, params=None, timeout=5):
        return None

    client._request = request
    assert not await client.async_read_settings()


async def test_discovery_reads_the_output_again_for_an_unpushed_change(
    setup_select,  # noqa: F811
):
    """Switched between two devices with the remote and nothing pushed."""
    env = setup_select
    entity, _, client = await _s90c_select(env)
    env.clock[0] += 10
    env.coordinator.emit(speakerSelect="external")
    in_use = [QSYMPHONY]
    asked = _answering(client, in_use)
    await entity._async_discover()
    assert asked == ["get.settings.data"]
    assert entity.current_option == QSYMPHONY


async def test_discovery_does_not_read_when_the_output_is_not_external(
    setup_select,  # noqa: F811
):
    env = setup_select
    entity, ip, client = await _s90c_select(env)
    ip.async_get_speaker_select.return_value = "internal"
    await entity.async_update()
    asked = _answering(client, [SOUNDBAR])
    await entity._async_discover()
    assert asked == []


async def test_a_fresh_read_ends_the_hold_of_a_switch_made_from_ha(
    setup_select,  # noqa: F811
):
    """The TV never followed the switch: the read says what it is on."""
    env = setup_select
    entity, _, client = await _s90c_select(env)
    await entity.async_select_option(QSYMPHONY)
    env.clock[0] += 10
    env.coordinator.emit(speakerSelect="external")
    assert entity.current_option == QSYMPHONY  # held, nothing pushed yet
    _answering(client, [SOUNDBAR])
    await entity._async_discover()
    assert entity.current_option == SOUNDBAR
    env.clock[0] += 10
    env.coordinator.emit(speakerSelect="external")
    assert entity.current_option == SOUNDBAR


async def test_a_read_started_before_a_switch_from_ha_does_not_end_its_hold(
    setup_select,  # noqa: F811
):
    env = setup_select
    entity, _, client = await _s90c_select(env)
    env.clock[0] += 10
    env.coordinator.emit(speakerSelect="external")

    async def request(request, params=None, timeout=5):
        # The switch from HA lands while the read is on the wire.
        await entity.async_select_option(QSYMPHONY)
        client._handle(_settings(SOUNDBAR))
        return {"response": []}

    client._request = request
    await entity._async_discover()
    assert entity.current_option == QSYMPHONY
