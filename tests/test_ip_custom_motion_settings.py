"""Settings the TV only takes with Auto Motion Plus on Custom.

Measured on a QE55LS03DAUXXN, notes/QE55LS03DAUXXN/IPCONTROL_LIVE.md: noise
reduction, blur, judder and LED Clear Motion are refused with -32002 otherwise,
and Auto Motion Plus itself is refused while Quick Media Switching is on. The
code alone does not say why, so the error has to.
"""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from custom_components.samsungtv_smart import ip_settings as ips
from custom_components.samsungtv_smart.api.ipcontrol import (
    PICTURE_WRITE_METHODS,
    SamsungIPControlModeLockedError,
)
from custom_components.samsungtv_smart.number import SamsungTVIPSettingNumber
from custom_components.samsungtv_smart.select import SamsungTVIPSettingSelect
from custom_components.samsungtv_smart.switch import SamsungTVIPSettingSwitch
from homeassistant.exceptions import HomeAssistantError

CC = Path(__file__).parents[1] / "custom_components" / "samsungtv_smart"
ALL = {s.key: s for s in (*ips.IP_SELECTS, *ips.IP_SWITCHES, *ips.IP_NUMBERS)}
DOMAINS = {
    "ip_digital_clean_view": "select",
    "ip_led_clear_motion": "switch",
    "ip_blur_reduction": "number",
    "ip_judder_reduction": "number",
}


class _Client:
    def __init__(self, refuse=False):
        self.refuse = refuse
        self.sent = []

    async def async_get_setting(self, method, param):
        return "Auto"

    async def async_set_setting(self, method, param, value):
        self.sent.append((method, param, value))
        if self.refuse:
            error = SamsungIPControlModeLockedError("general advice (-32002)")
            error.code = -32002
            raise error
        return value


def _entity(monkeypatch, cls, key, client):
    entity = cls(
        None, SimpleNamespace(entry_id="tv"), "192.0.2.1", "TV", "uid", ALL[key]
    )
    entity._client = lambda: client
    entity.async_write_ha_state = lambda: None
    monkeypatch.setattr(ips, "clear_token_problem", lambda *a: None)
    return entity


def test_numbers_send_an_integer_within_the_menu_range(monkeypatch):
    for key, param in (
        ("ip_blur_reduction", "AMP.blurReduction"),
        ("ip_judder_reduction", "AMP.judderReduction"),
    ):
        client = _Client()
        entity = _entity(monkeypatch, SamsungTVIPSettingNumber, key, client)
        assert (entity.native_min_value, entity.native_max_value) == (0, 10)
        asyncio.run(entity.async_set_native_value(3.0))
        assert client.sent == [(f"{param}Control", param, 3)]
        assert isinstance(client.sent[0][2], int)
        assert entity.native_value == 3


def test_noise_reduction_sends_the_menu_word(monkeypatch):
    client = _Client()
    entity = _entity(
        monkeypatch, SamsungTVIPSettingSelect, "ip_digital_clean_view", client
    )
    assert entity.options == ["off", "standard", "high"]
    asyncio.run(entity.async_select_option("high"))
    assert client.sent == [("digitalCleanViewControl", "digitalCleanView", "High")]
    assert entity.current_option == "high"


def test_led_clear_motion_sends_on_and_off(monkeypatch):
    client = _Client()
    entity = _entity(
        monkeypatch, SamsungTVIPSettingSwitch, "ip_led_clear_motion", client
    )
    asyncio.run(entity.async_turn_on())
    assert entity.is_on is True
    asyncio.run(entity.async_turn_off())
    assert entity.is_on is False
    assert [value for *_, value in client.sent] == ["On", "Off"]


@pytest.mark.parametrize(
    ("key", "option", "words"),
    [
        ("ip_digital_clean_view", "high", ("Auto Motion Plus", "Custom")),
        (
            "ip_auto_motion_plus",
            "auto",
            ("Quick Media Switching", "type is not PC", "Game Mode"),
        ),
        ("ip_hdr_tone_mapping", "static", ("HDR content",)),
    ],
)
def test_a_refusal_says_what_the_tv_needs(monkeypatch, key, option, words):
    entity = _entity(monkeypatch, SamsungTVIPSettingSelect, key, _Client(refuse=True))
    entity._live = True
    with pytest.raises(HomeAssistantError) as raised:
        asyncio.run(entity.async_select_option(option))
    for word in (*words, "-32002"):
        assert word in str(raised.value)
    # The client's general advice would contradict the measured condition.
    assert "general advice" not in str(raised.value)
    assert entity._live is True  # a TV-side state: the entity stays available


def test_a_refusal_without_a_known_condition_adds_none(monkeypatch):
    entity = _entity(
        monkeypatch,
        SamsungTVIPSettingSelect,
        "ip_contrast_enhancer",
        _Client(refuse=True),
    )
    with pytest.raises(HomeAssistantError) as raised:
        asyncio.run(entity.async_select_option("low"))
    assert str(raised.value) == (
        "The TV refuses this right now (general advice (-32002))"
    )


def test_they_are_picture_writes_disabled_by_default_and_translated():
    files = [CC / "strings.json", *sorted((CC / "translations").glob("*.json"))]
    for key, domain in DOMAINS.items():
        assert ALL[key].method in PICTURE_WRITE_METHODS
        assert ALL[key].needs == ips.NEEDS_CUSTOM_MOTION
        for path in files:
            entity = json.loads(path.read_text(encoding="utf-8"))["entity"]
            translated = "ip_auto_motion_plus" in entity["select"]
            assert (key in entity.get(domain, {})) == translated, (key, path)
    assert ips.IPSettingEntity._attr_entity_registry_enabled_default is False
