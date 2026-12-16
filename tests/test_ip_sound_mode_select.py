"""Sound mode over IP Control (#523).

Local-only setups could read the sound mode (getTVStates) but not change it.
soundModeControl takes writes, so a select offers Standard and Amplify, the
two modes nearly every TV has, and learns any other mode the TV reports (the
internal name of Adaptive Sound is not known), writing it back verbatim.
"""

import asyncio
from types import SimpleNamespace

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
