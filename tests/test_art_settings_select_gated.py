"""Art Mode settings selects stop polling outside Art Mode.

On a Frame showing a streaming app, the motion timer, motion sensitivity and
brightness sensor selects asked get_artmode_settings every 30 s. The art-app
does not answer then: each poll waited for its timeout ("Update ... is taking
over 10 seconds"), and their timeouts tripped the art channel's wedge breaker
every few minutes for hours (Frame chambre, 192.168.1.31). They now skip the
read while the media player reports the TV on with Art Mode off, as the Frame
Art coordinator does for its art-only reads (#273).
"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.samsungtv_smart.select import (
    SamsungTVArtBrightnessSensorSelect,
    SamsungTVArtMotionSensitivitySelect,
    SamsungTVArtMotionTimerSelect,
)

CLASSES = (
    SamsungTVArtMotionTimerSelect,
    SamsungTVArtMotionSensitivitySelect,
    SamsungTVArtBrightnessSensorSelect,
)


def _select(cls, mp_state):
    art_api = SimpleNamespace(
        get_artmode_settings=AsyncMock(return_value={"value": "on"})
    )
    select = cls(
        None, SimpleNamespace(entry_id="tv"), art_api, "TV", "uid", ["off", "on"], "off"
    )
    select._media_player_state = lambda: mp_state
    return select


def _mp(state, art):
    return SimpleNamespace(state=state, attributes={"art_mode_status": art})


@pytest.mark.parametrize("cls", CLASSES)
def test_no_read_while_an_input_or_app_is_on_screen(cls):
    select = _select(cls, _mp("on", "off"))
    asyncio.run(select.async_update())
    select._art_api.get_artmode_settings.assert_not_awaited()
    assert select.current_option == "off"  # last known value kept


@pytest.mark.parametrize("cls", CLASSES)
def test_read_in_art_mode(cls):
    select = _select(cls, _mp("off", "on"))  # art shown, player reported off
    asyncio.run(select.async_update())
    select._art_api.get_artmode_settings.assert_awaited_once()
    assert select.current_option == "on"


@pytest.mark.parametrize("cls", CLASSES)
def test_read_when_the_art_status_is_unknown(cls):
    select = _select(cls, _mp("on", None))
    asyncio.run(select.async_update())
    select._art_api.get_artmode_settings.assert_awaited_once()


@pytest.mark.parametrize("cls", CLASSES)
def test_no_read_while_the_tv_is_off(cls):
    select = _select(cls, _mp("off", "off"))
    asyncio.run(select.async_update())
    select._art_api.get_artmode_settings.assert_not_awaited()
