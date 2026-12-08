"""The remote entity mirrors the media player's power state.

It had no ``is_on``, so ``remote.<tv>`` read ``unknown`` forever, even while
the TV was on. It now follows the media player it drives: on while that is
on (playing, idle, paused...), off in off or standby, unavailable with it.
"""

from unittest.mock import MagicMock

import pytest

from custom_components.samsungtv_smart.remote import SamsungTVRemote
from homeassistant.const import CONF_HOST, STATE_UNAVAILABLE, STATE_UNKNOWN

MP = "media_player.frame"


def _remote(hass):
    remote = SamsungTVRemote({CONF_HOST: "192.0.2.1"}, "entry", MP)
    remote.hass = hass
    remote.entity_id = "remote.frame"
    return remote


@pytest.mark.parametrize(
    ("mp_state", "is_on", "available"),
    [
        ("on", True, True),
        ("playing", True, True),
        ("idle", True, True),
        ("paused", True, True),
        ("off", False, True),
        ("standby", False, True),
        (STATE_UNKNOWN, None, True),
        (STATE_UNAVAILABLE, None, False),
    ],
)
async def test_state_mirrors_media_player(hass, mp_state, is_on, available):
    hass.states.async_set(MP, mp_state)
    remote = _remote(hass)
    assert remote.is_on is is_on
    assert remote.available is available


async def test_no_media_player_state_yet(hass):
    remote = _remote(hass)
    assert remote.is_on is None
    assert remote.available is False


async def test_media_player_change_updates_the_remote(hass):
    hass.states.async_set(MP, "off")
    remote = _remote(hass)
    remote.async_write_ha_state = MagicMock()
    await remote.async_added_to_hass()

    hass.states.async_set(MP, "on")
    await hass.async_block_till_done()
    remote.async_write_ha_state.assert_called()
    assert remote.is_on is True

    remote.async_write_ha_state.reset_mock()
    hass.states.async_set("media_player.other", "on")
    await hass.async_block_till_done()
    remote.async_write_ha_state.assert_not_called()

    # Unsubscribed on removal.
    await remote.async_remove()
    remote.async_write_ha_state.reset_mock()
    hass.states.async_set(MP, "off")
    await hass.async_block_till_done()
    remote.async_write_ha_state.assert_not_called()
