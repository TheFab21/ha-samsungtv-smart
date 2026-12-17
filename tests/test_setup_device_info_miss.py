"""A missed device information read at setup is not permanent for the entry.

Setup reads http://<tv>:8001/api/v2/ once the websocket pairing is accepted, to
take the TV's id (or its MAC) as the entry's identity. The read was tried once,
inside two seconds. On a 2023 S90C (QE65S90C, 23_PTM_QD_T09) it timed out right
after the pairing prompt was accepted; the same request answered in 25 ms a few
minutes later, with both ``device.id`` and ``device.wifiMac``. The entry was
created with the host address as its identity, and Reconfigure refused such an
entry outright ("The TV's unique ID is based on the host address"), so IP
Control could never be paired on it without deleting the entry.

Now the read is tried again before settling for the address, and an entry that
did end up with the address as its identity can be reconfigured like any other.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.samsungtv_smart import SamsungTVInfo, config_flow
from custom_components.samsungtv_smart.const import (
    AUTH_METHOD_NONE,
    CONF_AUTH_METHOD,
    CONF_IP_CONTROL_PORT,
    CONF_IP_CONTROL_TOKEN,
    CONF_WS_NAME,
    DOMAIN,
    RESULT_SUCCESS,
)
from homeassistant import config_entries, data_entry_flow
from homeassistant.const import (
    CONF_HOST,
    CONF_ID,
    CONF_MAC,
    CONF_NAME,
    CONF_PORT,
    CONF_TOKEN,
)

FLOW = config_flow.SamsungTVConfigFlow
HOST = "192.0.2.10"
OTHER_HOST = "192.0.2.11"
TV_ID = "0f2e4c1a-0000-4000-8000-00000000s90c"
TV_MAC = "aa:bb:cc:dd:ee:ff"
# What get_device_info makes of the S90C's /api/v2/ answer.
ANSWER = {
    "device_id": TV_ID,
    "device_name": "Samsung S90C 65",
    "device_model": "QE65S90CATXXU",
    "device_os": "Tizen",
    "device_mac": TV_MAC,
}


@pytest.fixture
def tv(monkeypatch):
    """A TV that accepts the websocket pairing; each test scripts the read."""
    state = {"host": HOST}

    async def paired(self, session, api_key=None, st_device_id=None, **_):
        self._ws_port = 8002
        self._ws_token = "ws-token"
        self._ping_port = 0
        return RESULT_SUCCESS

    monkeypatch.setattr(SamsungTVInfo, "try_connect", paired)
    monkeypatch.setattr(config_flow, "_get_ip", lambda host: state["host"])
    monkeypatch.setattr(config_flow, "DEVICE_INFO_RETRY_DELAY", 0, raising=False)
    # Creating or reloading the entry would set the integration up for real.
    with (
        patch.object(FLOW, "_async_oauth_available", return_value=False),
        patch("custom_components.samsungtv_smart.async_setup", return_value=True),
        patch("custom_components.samsungtv_smart.async_setup_entry", return_value=True),
    ):
        yield state


def _read(*answers):
    return patch.object(config_flow, "get_device_info", AsyncMock(side_effect=answers))


async def _set_up(hass):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"auth_method": AUTH_METHOD_NONE}
    )
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "tv.local", CONF_NAME: "TV"}
    )


def _address_identified_entry(hass):
    """The entry the S90C was left with: nothing of the TV's own in it."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="TV",
        unique_id=HOST,
        data={
            CONF_HOST: HOST,
            CONF_NAME: "TV",
            CONF_PORT: 8002,
            CONF_WS_NAME: "TV",
            CONF_AUTH_METHOD: AUTH_METHOD_NONE,
            CONF_TOKEN: "ws-token",
        },
    )
    entry.add_to_hass(hass)
    return entry


async def _reconfigure(hass, entry):
    return await hass.config_entries.flow.async_init(
        DOMAIN,
        context={
            "source": config_entries.SOURCE_RECONFIGURE,
            "entry_id": entry.entry_id,
        },
    )


async def test_a_read_missed_once_is_tried_again_and_gives_the_tv_identity(hass, tv):
    with _read({}, ANSWER) as read:
        result = await _set_up(hass)

    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    assert read.await_count == 2
    assert result["result"].unique_id == TV_ID
    assert result["data"][CONF_ID] == TV_ID
    assert result["data"][CONF_MAC] == TV_MAC


async def test_a_read_that_answers_at_once_is_not_repeated(hass, tv):
    with _read(ANSWER, AssertionError("one read is enough")) as read:
        result = await _set_up(hass)

    assert result["result"].unique_id == TV_ID
    assert read.await_count == 1


async def test_a_tv_that_never_answers_the_read_is_still_added(hass, tv):
    with _read({}, {}, {}, {}, {}, {}) as read:
        result = await _set_up(hass)

    assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY
    assert 1 < read.await_count < 6  # tried again, but not for ever
    assert result["result"].unique_id == HOST
    assert CONF_ID not in result["data"]


async def test_an_address_identified_entry_gets_the_reconfigure_menu(hass, tv):
    entry = _address_identified_entry(hass)

    result = await _reconfigure(hass, entry)

    assert result["type"] is data_entry_flow.FlowResultType.MENU
    assert "reconfigure_ip_control" in result["menu_options"]


async def test_an_address_identified_entry_can_pair_ip_control(hass, tv):
    entry = _address_identified_entry(hass)
    client = SimpleNamespace(
        async_pair=AsyncMock(return_value="ip-token"),
        async_get_device_information=AsyncMock(
            return_value={
                "modelID": "23_PTM_QD_T09",
                "FWVersion": "T-PTMCDEUC-0090-2220.4",
            }
        ),
    )

    result = await _reconfigure(hass, entry)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "reconfigure_ip_control"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"pair_now": True}
    )
    assert result["step_id"] == "reconfigure_ip_pair"
    with patch(
        "custom_components.samsungtv_smart.api.ipcontrol.SamsungIPControl",
        return_value=client,
    ):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})

    assert result["type"] is data_entry_flow.FlowResultType.ABORT
    assert result["reason"] == "ip_control_pair_successful"
    assert entry.data[CONF_IP_CONTROL_TOKEN] == "ip-token"
    assert entry.data[CONF_IP_CONTROL_PORT] == 1516
    # The entities are registered under the entry id while the entry has no
    # TV id; pairing must not hand them a new one.
    assert entry.unique_id == HOST
    assert CONF_ID not in entry.data


async def test_a_new_address_keeps_an_address_identified_entry_findable(hass, tv):
    entry = _address_identified_entry(hass)
    tv["host"] = OTHER_HOST

    result = await _reconfigure(hass, entry)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "reconfigure_connection"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "tv.local"}
    )

    assert result["type"] is data_entry_flow.FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_HOST] == OTHER_HOST
    assert entry.unique_id == OTHER_HOST


async def test_the_same_tv_is_still_already_configured(hass, tv):
    _address_identified_entry(hass)

    with _read(ANSWER) as read:
        result = await _set_up(hass)

    assert result["type"] is data_entry_flow.FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert read.await_count == 0  # refused before the TV is asked anything


async def test_a_tv_known_by_its_id_is_already_configured_at_a_new_address(hass, tv):
    MockConfigEntry(
        domain=DOMAIN,
        unique_id=TV_ID,
        data={CONF_HOST: HOST, CONF_NAME: "TV", CONF_ID: TV_ID, CONF_WS_NAME: "TV"},
    ).add_to_hass(hass)
    tv["host"] = OTHER_HOST

    with _read({}, ANSWER):
        result = await _set_up(hass)

    assert result["type"] is data_entry_flow.FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1
