"""The first Frame Art refresh waits for the media player's first state.

Measured on a 2023 Frame showing an app: the sensor refreshed 80 ms before the
media player published "Art Mode off", so it sent the art-only reads. The art app
does not answer there, and three timeouts tripped the wedge breaker at every
restart of Home Assistant.
"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.samsungtv_smart import sensor


def _refresh(monkeypatch, states):
    """Run the first refresh; ``states`` is what each check finds published."""
    published = SimpleNamespace(state=None)
    seen = iter(states)

    async def _sleep(_delay):
        published.state = next(seen, published.state)

    published.state = next(seen, None)
    sleep = AsyncMock(side_effect=_sleep)
    monkeypatch.setattr(sensor.asyncio, "sleep", sleep)

    coordinator = object.__new__(sensor.FrameArtCoordinator)
    coordinator._entry = SimpleNamespace(entry_id="tv")
    coordinator._log = sensor._LOGGER
    coordinator._hass = SimpleNamespace(
        states=SimpleNamespace(get=lambda _entity_id: published.state)
    )
    player = SimpleNamespace(
        config_entry_id="tv", domain="media_player", entity_id="media_player.tv"
    )
    monkeypatch.setattr(
        "homeassistant.helpers.entity_registry.async_get",
        lambda _hass: SimpleNamespace(entities={"tv": player}),
    )
    refreshed_with = []

    async def _request_refresh():
        refreshed_with.append(published.state)

    coordinator.async_request_refresh = _request_refresh
    asyncio.run(coordinator.async_initial_refresh())
    assert len(refreshed_with) == 1
    return refreshed_with[0], sleep.await_count


def _state(state, art=None):
    return SimpleNamespace(
        state=state, attributes={"art_mode_status": art} if art else {}
    )


@pytest.mark.parametrize(
    "first", [_state("on", "off"), _state("on", "on"), _state("off", "off")]
)
def test_it_waits_for_the_media_player(monkeypatch, first):
    assert _refresh(monkeypatch, [None, None, first]) == (first, 2)


def test_it_does_not_wait_when_the_state_is_there(monkeypatch):
    on = _state("on", "off")
    assert _refresh(monkeypatch, [on]) == (on, 0)


@pytest.mark.parametrize("silent", [None, _state("unknown"), _state("on")])
def test_a_silent_media_player_does_not_hold_it_back(monkeypatch, silent):
    assert _refresh(monkeypatch, [silent]) == (silent, sensor.INITIAL_REFRESH_CHECKS)
