"""Model flags read from the TV: which are asked, and how they are used.

Values of the two Frames in notes/T-PTMHDEUC/PICTURE_SETTINGS_GATING.md. The
2023 one has no Quick Media Switching, so an error must not advise turning it
off there.
"""

import asyncio
import json
from types import SimpleNamespace

import pytest

from custom_components.samsungtv_smart import diagnostics
from custom_components.samsungtv_smart import ip_settings as ips
from custom_components.samsungtv_smart.api import mobilebff as bff
from custom_components.samsungtv_smart.api.ipcontrol import (
    SamsungIPControlError,
    SamsungIPControlModeLockedError,
)
from custom_components.samsungtv_smart.const import DATA_MOBILEBFF, DOMAIN
from custom_components.samsungtv_smart.select import SamsungTVIPSettingSelect
from homeassistant.exceptions import HomeAssistantError


class _WS:
    """Answers each read from ``values``; a key not in it gets no answer."""

    closed = False

    def __init__(self, client, values):
        self.client, self.values, self.sent = client, values, []

    async def send_str(self, text):
        request = json.loads(json.loads(text)["params"]["data"])
        self.sent.append((request["id"], request["params"].get("key")))
        key = request["params"].get("key")
        if key in self.values:
            data = {
                "id": request["id"],
                "seqId": request["seqId"],
                "response": {"value": self.values[key]},
            }
            self.client._handle({"event": bff.EVENT, "data": json.dumps(data)})


def _read(values):
    client = bff.SamsungMobileBFF(None, "192.0.2.1", "t", lambda: True)
    client._ws = _WS(client, values)
    asyncio.run(client._read_model_flags())
    return client


def _answers(**changed):
    return {
        key: changed.get(name, 0 if request.endswith("int") else False)
        for name, (request, key) in bff.MODEL_FLAGS.items()
    }


def test_only_the_fixed_list_is_read():
    client = _read(_answers(tv_year=24, uhd_panel=True, quick_media_switching=True))
    assert client._ws.sent == list(bff.MODEL_FLAGS.values())
    assert all(
        request.startswith(("get.system.info.", "get.systemInfo.getValue."))
        for request, _key in client._ws.sent
    )
    assert client.model_flags["tv_year"] == 24
    assert client.model_flags["uhd_panel"] is True
    assert client.model_flags["local_dimming"] == 0


def test_a_tv_that_does_not_answer_is_asked_once_and_leaves_no_flags(monkeypatch):
    async def no_wait(future, timeout):
        raise asyncio.TimeoutError

    monkeypatch.setattr(bff.asyncio, "wait_for", no_wait)
    client = _read({})
    assert len(client._ws.sent) == 1
    assert client.model_flags == {}


def _refusal(monkeypatch, key, option, flags, motion="Auto"):
    setting = next(s for s in ips.IP_SELECTS if s.key == key)
    channel = SimpleNamespace(model_flags=flags)
    hass = SimpleNamespace(data={DOMAIN: {"tv": {DATA_MOBILEBFF: channel}}})
    entity = SamsungTVIPSettingSelect(
        hass, SimpleNamespace(entry_id="tv"), "192.0.2.1", "TV", "uid", setting
    )

    class _Ip:
        async def async_set_setting(self, method, param, value):
            error = SamsungIPControlModeLockedError("general advice")
            error.code = -32002
            raise error

        async def async_get_setting(self, method, param):
            assert (method, param) == ("autoMotionPlusControl", "autoMotionPlus")
            if motion is None:
                raise SamsungIPControlError("no answer")
            return motion

    entity._client = lambda: _Ip()
    with pytest.raises(HomeAssistantError) as raised:
        asyncio.run(entity.async_select_option(option))
    return str(raised.value)


@pytest.mark.parametrize("flags", [{}, {"quick_media_switching": True}])
def test_quick_media_switching_is_named_when_the_tv_may_have_it(monkeypatch, flags):
    text = _refusal(monkeypatch, "ip_auto_motion_plus", "auto", flags)
    assert "Quick Media Switching" in text
    text = _refusal(monkeypatch, "ip_digital_clean_view", "high", flags)
    assert "Custom" in text and "Quick Media Switching" in text


def test_quick_media_switching_is_not_named_on_a_model_without_it(monkeypatch):
    flags = {"quick_media_switching": False}
    text = _refusal(monkeypatch, "ip_auto_motion_plus", "auto", flags)
    assert text == (
        "The TV refuses this right now: check on the TV that this input's type "
        "is not PC and that Game Mode is off (error -32002)"
    )
    text = _refusal(monkeypatch, "ip_digital_clean_view", "high", flags)
    assert "Custom" in text and "Quick Media Switching" not in text
    assert "type is not PC" in text
    text = _refusal(monkeypatch, "ip_hdr_tone_mapping", "static", flags)
    assert "HDR content" in text


def test_a_value_refused_with_custom_motion_is_not_told_to_set_it(monkeypatch):
    flags = {"quick_media_switching": False}
    text = _refusal(monkeypatch, "ip_digital_clean_view", "high", flags, "Custom")
    assert "first" not in text
    assert "this model may not have it (error -32002)" in text


def test_the_advice_stays_when_auto_motion_plus_cannot_be_read(monkeypatch):
    text = _refusal(monkeypatch, "ip_digital_clean_view", "high", {}, None)
    assert "set Auto Motion Plus to Custom first" in text


def test_other_settings_do_not_read_auto_motion_plus(monkeypatch):
    text = _refusal(monkeypatch, "ip_hdr_tone_mapping", "static", {}, "Custom")
    assert "HDR content" in text


def test_the_flags_are_in_the_diagnostics(monkeypatch):
    monkeypatch.setattr(diagnostics, "_async_power_report", lambda *a: None)
    monkeypatch.setattr(diagnostics, "_async_device_ha_info", lambda *a: None)
    entry = SimpleNamespace(
        entry_id="tv", unique_id="uid", data={}, as_dict=lambda: {"data": {}}
    )
    channel = SimpleNamespace(model_flags={"tv_year": 23, "uhd_panel": False})

    def run(entry_data):
        hass = SimpleNamespace(data={DOMAIN: {"tv": entry_data}})
        return asyncio.run(diagnostics.async_get_config_entry_diagnostics(hass, entry))

    assert run({DATA_MOBILEBFF: channel})["model_flags"] == channel.model_flags
    assert "model_flags" not in run({})
