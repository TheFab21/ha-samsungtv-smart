"""SmartThings Personal Access Tokens are no longer supported (December 2026).

Samsung deactivated the API keys of accounts without a paid SmartThings API
plan, and a PAT expired after 24 hours anyway. The token is no longer offered,
an entry still holding one runs local only with a Repairs issue, and
reconfiguring it defaults to local only.
"""

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.samsungtv_smart import (
    _async_check_pat_entry,
    async_get_samsungtv_api_key,
    config_flow,
    is_pat_entry,
)
from custom_components.samsungtv_smart.const import (
    AUTH_METHOD_NONE,
    AUTH_METHOD_OAUTH,
    AUTH_METHOD_PAT,
    AUTH_METHOD_ST_ENTRY,
    CONF_AUTH_METHOD,
    CONF_OAUTH_TOKEN,
    CONF_ST_ENTRY_UNIQUE_ID,
    CONF_WS_NAME,
    DOMAIN,
    RESULT_SUCCESS,
)
from homeassistant import data_entry_flow
from homeassistant.const import (
    CONF_API_KEY,
    CONF_DEVICE_ID,
    CONF_HOST,
    CONF_NAME,
    CONF_PORT,
)
from homeassistant.helpers import issue_registry as ir

FLOW = config_flow.SamsungTVConfigFlow

PAT_DATA = {
    CONF_HOST: "192.168.1.50",
    CONF_NAME: "Salon",
    CONF_WS_NAME: "Salon",
    CONF_PORT: 8002,
    CONF_API_KEY: "dead-pat",
    CONF_DEVICE_ID: "st-device",
    CONF_AUTH_METHOD: AUTH_METHOD_PAT,
}


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ({CONF_API_KEY: "k", CONF_AUTH_METHOD: AUTH_METHOD_PAT}, True),
        ({CONF_API_KEY: "k"}, True),  # legacy entry without auth_method
        ({CONF_AUTH_METHOD: AUTH_METHOD_PAT}, False),  # no key at all
        # OAuth entries can be labeled "pat": the token doubles as the key.
        (
            {
                CONF_API_KEY: "k",
                CONF_AUTH_METHOD: AUTH_METHOD_PAT,
                CONF_OAUTH_TOKEN: {"access_token": "k", "refresh_token": "r"},
            },
            False,
        ),
        ({CONF_API_KEY: "k", CONF_ST_ENTRY_UNIQUE_ID: "st"}, False),
        ({CONF_API_KEY: "k", CONF_AUTH_METHOD: AUTH_METHOD_OAUTH}, False),
        ({CONF_API_KEY: "k", CONF_AUTH_METHOD: AUTH_METHOD_ST_ENTRY}, False),
        ({CONF_AUTH_METHOD: AUTH_METHOD_NONE}, False),
    ],
)
def test_is_pat_entry(data, expected):
    assert is_pat_entry(data) is expected


async def test_a_pat_entry_gets_no_api_key(hass):
    entry = MockConfigEntry(domain=DOMAIN, title="Salon", data=PAT_DATA)
    entry.add_to_hass(hass)
    assert await async_get_samsungtv_api_key(hass, entry) is None


async def test_a_pat_entry_raises_a_repair_that_goes_away(hass):
    entry = MockConfigEntry(domain=DOMAIN, title="Salon", data=dict(PAT_DATA))
    entry.add_to_hass(hass)
    issue_id = f"pat_no_longer_supported_{entry.entry_id}"

    assert _async_check_pat_entry(hass, entry) is True
    issue = ir.async_get(hass).async_get_issue(DOMAIN, issue_id)
    assert issue is not None
    assert issue.translation_key == "pat_no_longer_supported"
    assert issue.translation_placeholders == {"device_name": "Salon"}

    hass.config_entries.async_update_entry(
        entry, data={**PAT_DATA, CONF_AUTH_METHOD: AUTH_METHOD_NONE}
    )
    assert _async_check_pat_entry(hass, entry) is False
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None


def test_every_full_translation_has_the_repair_and_no_pat_field():
    import glob
    import json
    import os

    base = os.path.dirname(config_flow.__file__)
    for path in [os.path.join(base, "strings.json")] + glob.glob(
        os.path.join(base, "translations", "*.json")
    ):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        issues = data.get("issues")
        if not issues:
            continue
        issue = issues["pat_no_longer_supported"]
        assert "{device_name}" in issue["title"], path
        assert "{device_name}" in issue["description"], path
        steps = data["config"]["step"]
        assert "manual" not in steps, path
        assert "api_key" not in steps["reconfigure_auth"]["data"], path
        assert "st_entry_required" in data["config"]["error"], path


@pytest.fixture
def flow_env(monkeypatch):
    """No network: the TV answers, SmartThings is never asked."""
    state = {"api_keys": []}

    async def fake_try_connect(self, *, port=None, token=None, skip_info=False):
        state["api_keys"].append(self._api_key)
        self._tv_info = SimpleNamespace(ws_port=8002, ping_port=0)
        return RESULT_SUCCESS

    monkeypatch.setattr(FLOW, "_try_connect", fake_try_connect)
    monkeypatch.setattr(config_flow, "_get_ip", lambda host: "192.168.1.51")
    with (
        patch.object(FLOW, "_async_oauth_available", return_value=False),
        patch("custom_components.samsungtv_smart.async_setup_entry", return_value=True),
    ):
        yield state


async def _open(hass, entry, step):
    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is data_entry_flow.FlowResultType.MENU
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": step}
    )


def _choices(result):
    schema = result["data_schema"].schema
    key = next(k for k in schema if str(k) == "auth_method")
    return [o["value"] for o in schema[key].config["options"]], key.default()


async def test_reconfigure_auth_of_a_pat_entry_defaults_to_local_only(hass, flow_env):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Salon",
        unique_id="tv-uuid",
        data=dict(PAT_DATA),
        version=1,
        minor_version=2,
    )
    entry.add_to_hass(hass)

    result = await _open(hass, entry, "reconfigure_auth")
    values, default = _choices(result)
    assert AUTH_METHOD_PAT not in values
    assert default == AUTH_METHOD_NONE
    assert CONF_API_KEY not in {str(k) for k in result["data_schema"].schema}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"auth_method": AUTH_METHOD_NONE}
    )
    assert result["type"] is data_entry_flow.FlowResultType.ABORT
    assert entry.data[CONF_AUTH_METHOD] == AUTH_METHOD_NONE
    assert CONF_API_KEY not in entry.data
    assert not is_pat_entry(entry.data)


async def test_the_smartthings_link_needs_an_entry(hass, flow_env):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Salon",
        unique_id="tv-uuid",
        data=dict(PAT_DATA),
        version=1,
        minor_version=2,
    )
    entry.add_to_hass(hass)
    with patch.object(
        config_flow, "get_smartthings_entries", return_value={"st-1": "Home"}
    ):
        result = await _open(hass, entry, "reconfigure_auth")
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"auth_method": AUTH_METHOD_ST_ENTRY}
        )
    assert result["type"] is data_entry_flow.FlowResultType.FORM
    assert result["errors"] == {"base": "st_entry_required"}
    assert entry.data[CONF_API_KEY] == "dead-pat"  # nothing written


async def test_reconfigure_connection_tests_a_pat_entry_locally(hass, flow_env):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Salon",
        unique_id="tv-uuid",
        data=dict(PAT_DATA),
        version=1,
        minor_version=2,
    )
    entry.add_to_hass(hass)

    result = await _open(hass, entry, "reconfigure_connection")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "tv.local"}
    )
    assert result["type"] is data_entry_flow.FlowResultType.ABORT
    assert flow_env["api_keys"] == [None]
    assert entry.data[CONF_HOST] == "192.168.1.51"
    # The stored authentication is left as it was: the repair says what to do.
    assert entry.data[CONF_AUTH_METHOD] == AUTH_METHOD_PAT
    assert entry.data[CONF_API_KEY] == "dead-pat"
