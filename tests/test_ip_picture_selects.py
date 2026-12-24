"""Color space select, and HDR tone mapping read back as a menu index.

Measured on a QE55LS03DAUXXN: colorSpaceControl answers with the word it was
sent, HDRToneMappingControl takes "Static" / "Active" but answers "0" / "1".
See notes/QE55LS03DAUXXN/IPCONTROL_LIVE.md.
"""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from custom_components.samsungtv_smart import ip_settings as ips
from custom_components.samsungtv_smart.api.ipcontrol import (
    SamsungIPControlModeLockedError,
)
from custom_components.samsungtv_smart.ip_settings import IP_SELECTS
from custom_components.samsungtv_smart.select import SamsungTVIPSettingSelect

CC = Path(__file__).parents[1] / "custom_components" / "samsungtv_smart"


def _select(key):
    setting = next(s for s in IP_SELECTS if s.key == key)
    return SamsungTVIPSettingSelect(
        None, SimpleNamespace(entry_id="tv"), "192.0.2.1", "TV", "uid", setting
    )


def _written(select, option):
    sent = []

    async def write(value):
        sent.append(value)

    select._async_write = write
    asyncio.run(select.async_select_option(option))
    return sent


@pytest.mark.parametrize(
    ("reported", "option"),
    [
        ("0", "static"),
        ("1", "active"),
        ("Static", "static"),
        ("Active", "active"),
        ("2", None),
    ],
)
def test_hdr_tone_mapping_reads_the_word_and_the_index(reported, option):
    select = _select("ip_hdr_tone_mapping")
    select._apply(reported)
    assert select.current_option == option
    assert select.options == ["active", "static"]


def test_hdr_tone_mapping_still_writes_the_word():
    select = _select("ip_hdr_tone_mapping")
    select._apply("0")
    assert _written(select, "active") == ["Active"]
    assert _written(select, "static") == ["Static"]


@pytest.mark.parametrize("word", ["Auto", "Native", "Custom"])
def test_color_space_reads_and_writes_the_word(word):
    select = _select("ip_color_space")
    select._apply(word)
    assert select.current_option == word.lower()
    assert _written(select, word.lower()) == [word]


def test_color_space_does_not_offer_the_refused_value():
    assert _select("ip_color_space").options == ["auto", "native", "custom"]


def test_color_space_is_disabled_by_default():
    assert _select("ip_color_space").entity_registry_enabled_default is False


def test_color_space_is_named_wherever_hdr_tone_mapping_is():
    for path in [CC / "strings.json", *sorted((CC / "translations").glob("*.json"))]:
        selects = json.loads(path.read_text(encoding="utf-8"))["entity"]["select"]
        assert ("ip_color_space" in selects) == ("ip_hdr_tone_mapping" in selects), path
        if "ip_color_space" in selects:
            # Languages without the options only have the name.
            options = {"auto", "native", "custom"}
            if "ip_auto_motion_plus" in selects:
                assert set(selects["ip_color_space"]["state"]) == options, path
            assert selects["ip_color_space"]["name"].endswith("(IP Control)"), path


@pytest.mark.parametrize(
    ("reported", "option"),
    [("Low", "low"), ("Standard", "standard"), ("High", "high"), ("2", "standard")],
)
def test_local_dimming_reads_the_word_and_the_index(reported, option):
    select = _select("ip_local_dimming")
    select._apply(reported)
    assert select.current_option == option
    assert _written(select, "high") == ["High"]


def test_local_dimming_is_unavailable_when_the_tv_refuses_the_read(monkeypatch):
    select = _select("ip_local_dimming")

    class _NoZones:
        async def async_get_setting(self, method, param):
            assert (method, param) == ("localDimmingControl", "localDimming")
            raise SamsungIPControlModeLockedError("Server error (-32002)")

    select._client = lambda: _NoZones()
    select._live = True
    monkeypatch.setattr(ips, "tv_normal_viewing", lambda *a: True)
    asyncio.run(select.async_update())
    assert select._live is False
    assert select.current_option is None
