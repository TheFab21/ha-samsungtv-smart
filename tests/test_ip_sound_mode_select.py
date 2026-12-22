"""Sound mode over IP Control (#523).

Local-only setups could read the sound mode (getTVStates) but not change it.
soundModeControl takes writes, so a select offers Standard and Amplify, the
two modes nearly every TV has, and learns any other mode the TV reports (the
internal name of Adaptive Sound is not known), writing it back verbatim.
"""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from pytest_homeassistant_custom_component.common import MockEntityPlatform

from custom_components.samsungtv_smart import select as select_mod
from custom_components.samsungtv_smart.const import DOMAIN
from custom_components.samsungtv_smart.ip_settings import IP_SELECTS
from custom_components.samsungtv_smart.select import SamsungTVIPSettingSelect

SOUND = next(s for s in IP_SELECTS if s.key == "ip_sound_mode")


def _select(setting=SOUND):
    return SamsungTVIPSettingSelect(
        None, SimpleNamespace(entry_id="tv"), "192.0.2.1", "TV", "uid", setting
    )


def test_the_setting_writes_sound_mode_control():
    assert (SOUND.method, SOUND.param) == ("soundModeControl", "soundMode")
    assert SOUND.options == {"standard": "Standard", "amplify": "Amplify"}
    assert SOUND.learn is True


def test_a_known_mode_is_shown():
    select = _select()
    select._apply("Amplify")
    assert select.current_option == "amplify"
    assert select.options == ["standard", "amplify"]


def test_an_unknown_mode_is_learned_and_written_back_verbatim():
    select = _select()
    select._apply("Adaptive Sound")
    assert select.current_option == "adaptive_sound"
    assert select.options == ["standard", "amplify", "adaptive_sound"]

    written = []

    async def write(value):
        written.append(value)

    select._async_write = write
    asyncio.run(select.async_select_option("adaptive_sound"))
    assert written == ["Adaptive Sound"]


def test_a_mode_is_learned_once():
    select = _select()
    select._apply("Music")
    select._apply("Standard")
    select._apply("Music")
    assert select.options == ["standard", "amplify", "music"]


def test_other_selects_do_not_learn():
    other = next(s for s in IP_SELECTS if s.key == "ip_auto_motion_plus")
    select = _select(other)
    select._apply("Weird")
    assert select.current_option is None
    assert select.options == ["off", "auto", "custom"]


# --- soundbar modes and learned modes kept across a restart (#555) -----------

SOUNDBAR = [
    "externalstandard",
    "external3dsurround",
    "externaldtsvirtualx",
    "externalbassboost",
    "externalgame",
    "externaladaptive",
]


def test_one_soundbar_mode_offers_all_six():
    select = _select()
    assert not set(SOUNDBAR) & set(select.options)  # no soundbar, not offered
    select._apply("ExternalGame")
    assert select.current_option == "externalgame"
    assert select.options == ["standard", "amplify", *SOUNDBAR]

    written = []

    async def write(value):
        written.append(value)

    select._async_write = write
    asyncio.run(select.async_select_option("externaldtsvirtualx"))
    assert written == ["ExternalDTSVirtualX"]


def test_a_soundbar_mode_outside_the_six_is_learned_too():
    select = _select()
    select._apply("ExternalMusic")
    assert select.options == ["standard", "amplify", *SOUNDBAR, "externalmusic"]
    assert select.current_option == "externalmusic"


@pytest.mark.parametrize("value", ["", " ", "Unknown", "None", "null"])
def test_a_placeholder_is_not_learned(value):
    select = _select()
    select._apply(value)
    assert select.options == ["standard", "amplify"]
    assert select.current_option is None


def test_every_soundbar_mode_has_a_name():
    component = Path(select_mod.__file__).parent
    files = [component / "strings.json", *component.glob("translations/*.json")]
    checked = 0
    for file in files:
        selects = json.loads(file.read_text(encoding="utf-8"))["entity"].get("select")
        if selects and "ip_sound_mode" in selects:
            assert set(SOUNDBAR) <= set(selects["ip_sound_mode"]["state"]), file.name
            checked += 1
    assert checked >= 2


class _Coordinator:
    """The shared state poll, as the select sees it."""

    last_update_success = True

    def __init__(self):
        self.data = None
        self.listeners = []

    def async_add_listener(self, listener):
        self.listeners.append(listener)
        return lambda: self.listeners.remove(listener)

    def report(self, mode, at):
        self.data = {"tv": {"soundMode": mode}, "polled_at": at}
        for listener in list(self.listeners):
            listener()


def _followed(monkeypatch, viewing=True):
    coordinator = _Coordinator()
    monkeypatch.setattr(select_mod, "state_coordinator", lambda hass, eid: coordinator)
    monkeypatch.setattr(select_mod, "_tv_normal_viewing", lambda hass, eid: viewing)
    select = _select()
    select.writes = 0

    def _written():
        select.writes += 1

    select.async_write_ha_state = _written
    select._bind_state_poll()
    select._live = True
    select._last_read = 100.0
    return select, coordinator


def test_modes_seen_by_the_shared_poll_are_learned_and_shown(monkeypatch):
    select, coordinator = _followed(monkeypatch)
    coordinator.report("Movie", 110.0)
    assert select.options == ["standard", "amplify", "movie"]
    assert select.current_option == "movie"
    assert select.writes == 1
    coordinator.report("Movie", 120.0)
    assert select.writes == 1  # nothing changed


def test_a_poll_older_than_the_last_write_does_not_undo_it(monkeypatch):
    select, coordinator = _followed(monkeypatch)
    select._apply("Amplify")
    coordinator.report("Movie", 99.0)
    assert select.current_option == "amplify"
    assert "movie" in select.options  # still a mode this TV has


def test_the_shared_poll_is_ignored_outside_normal_viewing(monkeypatch):
    select, coordinator = _followed(monkeypatch, viewing=False)
    coordinator.report("Movie", 110.0)
    assert select.options == ["standard", "amplify"]


def test_other_selects_do_not_follow_the_shared_poll_or_store(monkeypatch):
    monkeypatch.setattr(
        select_mod, "state_coordinator", lambda hass, eid: pytest.fail("followed")
    )
    select = _select(next(s for s in IP_SELECTS if s.key == "ip_auto_motion_plus"))
    select._bind_state_poll()
    assert select.extra_restore_state_data is None


async def test_learned_modes_survive_a_reload(hass):
    """Through Home Assistant's own restore data, on a real platform."""
    entry = SimpleNamespace(entry_id="tv")

    async def add():
        platform = MockEntityPlatform(hass, domain="select", platform_name=DOMAIN)
        select = SamsungTVIPSettingSelect(hass, entry, "192.0.2.1", "TV", "uid", SOUND)
        select._attr_entity_registry_enabled_default = True
        await platform.async_add_entities([select])
        return platform, select

    platform, select = await add()
    select._apply("Music")
    select._apply("ExternalGame")
    learned = select.options
    assert learned == ["standard", "amplify", "music", *SOUNDBAR]
    await platform.async_remove_entity(select.entity_id)

    _, again = await add()
    assert again is not select
    assert again.options == learned
    assert again.current_option is None  # only the TV says what is active
    assert again._to_tv["externaldtsvirtualx"] == "ExternalDTSVirtualX"
