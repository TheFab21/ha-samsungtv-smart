"""A restart outside Art Mode keeps the art selects.

A 2023 Frame (QE32LS03C) stops answering art requests a while after Art Mode
ends. Restarting Home Assistant in that state made the motion and brightness
sensor selects unavailable and showed a matte of "none"; the loader asked ten
times, which tripped the art channel's wedge breaker, then never asked again.
"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.samsungtv_smart import art_select_cache, select as sel

ITEMS = {
    "motion_sensitivity": {"value": "3", "min": "1", "max": "3"},
    "motion_timer": {"value": "15", "valid_values": '["off","5","15"]'},
    "brightness_sensor_setting": {"value": "off"},
}


class _Store:
    disk: dict = {}

    def __init__(self, hass, version, key):
        self.key = key

    async def async_load(self):
        return self.disk.get(self.key)

    def async_delay_save(self, data, delay):
        self.disk[self.key] = data()

    async def async_remove(self):
        self.disk.pop(self.key, None)


class _Stop(Exception):
    """Ends a loader that would wait forever."""


@pytest.fixture
def cache(monkeypatch):
    monkeypatch.setattr(_Store, "disk", {})
    monkeypatch.setattr(art_select_cache, "Store", _Store)
    return art_select_cache.ArtSelectCache(None, "tv")


def _api(answers=True):
    async def _setting(name):
        return ITEMS[name] if answers else None

    return SimpleNamespace(
        get_device_info=AsyncMock(
            return_value={"support_motion_sensor": "TRUE"} if answers else None
        ),
        get_artmode_settings=AsyncMock(side_effect=_setting),
        get_matte_list=AsyncMock(return_value=None),
    )


def _screen(monkeypatch, *rests):
    """What the TV shows at each check; the loader is stopped after the last."""
    checks = iter(rests)

    def _rest(hass, entry_id):
        try:
            return next(checks)
        except StopIteration:
            raise _Stop from None

    monkeypatch.setattr(sel, "_art_app_rest", _rest)
    monkeypatch.setattr(sel.asyncio, "sleep", AsyncMock())


def _load_motion(api, cache=None):
    added = []
    try:
        asyncio.run(
            sel._load_motion_options(
                None,
                api,
                "TV",
                "uid",
                added.extend,
                SimpleNamespace(entry_id="tv"),
                cache,
            )
        )
    except _Stop:
        pass
    return {entity._setting_name: entity for entity in added}


def test_the_selects_come_back_without_asking_the_tv(monkeypatch, cache):
    _screen(monkeypatch, None)
    _load_motion(_api(), cache)

    after = art_select_cache.ArtSelectCache(None, "tv")
    asyncio.run(after.async_load())
    _screen(monkeypatch, *[sel.ART_IDLE] * 50, *[sel.ART_ASLEEP] * 50)
    api = _api(answers=False)
    added = _load_motion(api, after)

    assert added["motion_timer"].current_option == "15"
    assert added["motion_timer"].options == ["off", "5", "15"]
    assert added["motion_sensitivity"].current_option == "3"
    assert added["brightness_sensor_setting"].current_option == "off"
    api.get_device_info.assert_not_awaited()
    api.get_artmode_settings.assert_not_awaited()


def test_the_kept_values_are_replaced_once_art_mode_is_on(monkeypatch, cache):
    cache.remember("motion_timer", ["off", "5"], "5")
    _screen(monkeypatch, sel.ART_IDLE, None)
    added = _load_motion(_api(), cache)
    # Updated in place; the two selects not kept are added.
    assert len(added) == 3
    assert added["motion_timer"].options == ["off", "5", "15"]
    assert added["motion_timer"].current_option == "15"
    assert cache.get("motion_timer") == (["off", "5", "15"], "15")


def test_a_silent_tv_outside_art_mode_is_asked_one_question(monkeypatch):
    _screen(monkeypatch, *[sel.ART_IDLE] * 50)
    api = _api(answers=False)
    assert _load_motion(api) == {}
    # Three unanswered requests in a row trip the channel's wedge breaker.
    api.get_device_info.assert_awaited_once()
    api.get_artmode_settings.assert_not_awaited()


def test_art_mode_brings_the_selects_however_late(monkeypatch):
    _screen(monkeypatch, *[sel.ART_ASLEEP] * 500, *[sel.ART_IDLE] * 500, None)
    api = _api()
    api.get_device_info.side_effect = [None, {"support_motion_sensor": "TRUE"}]
    assert set(_load_motion(api)) == set(ITEMS)


def test_a_tv_that_answers_outside_art_mode_does_not_wait(monkeypatch):
    _screen(monkeypatch, sel.ART_IDLE)
    assert set(_load_motion(_api())) == set(ITEMS)


def _mattes(cache=None):
    args = (None, SimpleNamespace(entry_id="tv"), None, "TV", "uid", cache)
    selects = sel.SamsungTVMatteTypeSelect(*args), sel.SamsungTVMatteColorSelect(*args)
    for entity in selects:
        entity.platform = None
    return selects


def _load_mattes(monkeypatch, api, selects, known):
    monkeypatch.setattr(sel, "_frame_art_api_active", lambda hass, entry_id: True)
    try:
        asyncio.run(
            sel._load_matte_options(
                None, SimpleNamespace(entry_id="tv", title="TV"), api, *selects, known
            )
        )
    except _Stop:
        pass


def test_the_matte_is_kept_and_not_asked_again(monkeypatch, cache):
    cache.remember("matte_type", ["none", "flexible"], "flexible")
    cache.remember("matte_color", ["neutral", "polar"], "neutral")
    types, colors = _mattes(cache)
    _screen(monkeypatch, *[sel.ART_IDLE] * 50)
    api = _api()
    _load_mattes(monkeypatch, api, (types, colors), known=True)
    assert (types.current_option, colors.current_option) == ("flexible", "neutral")
    assert types.options == ["none", "flexible"]
    api.get_matte_list.assert_not_awaited()


def test_a_matte_nobody_read_is_unknown_not_none(monkeypatch):
    types, colors = _mattes()
    assert types.current_option is None
    _screen(monkeypatch, *[sel.ART_IDLE] * 50)
    api = _api()
    _load_mattes(monkeypatch, api, (types, colors), known=False)
    api.get_matte_list.assert_awaited_once()
    # Usable meanwhile, from the built-in catalogue.
    assert "shadowbox" in types.options and "polar" in colors.options
    assert types.current_option is None and colors.current_option is None


def test_a_matte_read_from_the_sensor_is_kept(cache):
    cache.remember("matte_type", ["none", "flexible", "modern"], "flexible")
    types, _colors = _mattes(cache)
    types._frame_art_sensor_state = lambda: SimpleNamespace(
        state="on", attributes={"current_matte_id": "modern_polar"}
    )
    asyncio.run(types.async_update())
    assert cache.get("matte_type") == (["none", "flexible", "modern"], "modern")


@pytest.mark.parametrize(
    "kept", [None, "x", {}, {"options": []}, {"options": "off", "value": "off"}]
)
def test_an_unusable_cache_is_ignored(cache, kept):
    cache._data = {"motion_timer": kept}
    assert cache.get("motion_timer") is None


def test_a_value_that_is_not_an_option_is_unknown(cache):
    cache.remember("motion_timer", ["off"], "99")
    assert cache.get("motion_timer") == (["off"], None)


@pytest.mark.parametrize(
    ("state", "art", "expected"),
    [
        ("off", "off", sel.ART_ASLEEP),
        ("off", None, sel.ART_ASLEEP),
        ("off", "on", None),
        ("on", "on", None),
        ("on", "off", sel.ART_IDLE),
        ("on", None, None),
        ("unavailable", "off", None),
        ("unknown", None, None),
    ],
)
def test_only_positive_evidence_puts_the_art_app_at_rest(
    monkeypatch, state, art, expected
):
    player = SimpleNamespace(domain="media_player", entity_id="media_player.tv")
    registry = SimpleNamespace(
        entities=SimpleNamespace(get_entries_for_config_entry_id=lambda _id: [player])
    )
    monkeypatch.setattr(sel.er, "async_get", lambda _hass: registry)
    published = SimpleNamespace(state=state, attributes={"art_mode_status": art})
    hass = SimpleNamespace(states=SimpleNamespace(get=lambda _id: published))
    assert sel._art_app_rest(hass, "tv") == expected
