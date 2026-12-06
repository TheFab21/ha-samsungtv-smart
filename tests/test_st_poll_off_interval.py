"""SmartThings keepalive while the TV is off is an option, not a fixed 30 s (#487).

A fixed 30 s keepalive cost 2,880 cloud calls a day per TV in standby, close
to the whole 100,000 calls/month of Samsung's Developer Plan for one TV. A
Frame showing art reads as off to Home Assistant, so it was polled at that
rate all day. `st_poll_off_interval` makes it configurable: 0 (never while
off — power-on is left to local detection) or 30..3600 s, default 300.
"""

from types import SimpleNamespace

import pytest

from custom_components.samsungtv_smart import media_player as mp
from custom_components.samsungtv_smart import sensor as sensor_mod
from custom_components.samsungtv_smart.const import (
    CONF_ST_POLL_OFF_INTERVAL,
    DEFAULT_ST_POLL_OFF_INTERVAL,
    MAX_ST_POLL_OFF_INTERVAL,
    MIN_ST_POLL_OFF_INTERVAL,
    ST_POLL_OFF_DISABLED,
    clamp_st_poll_off_interval,
)
from custom_components.samsungtv_smart.media_player import SamsungTVDevice
from homeassistant.components.media_player import MediaPlayerState

# --- the option's values ------------------------------------------------------


def test_the_default_is_quota_safe():
    assert DEFAULT_ST_POLL_OFF_INTERVAL == 300


@pytest.mark.parametrize(
    ("given", "used"),
    [
        (0, ST_POLL_OFF_DISABLED),
        (-5, ST_POLL_OFF_DISABLED),
        (1, MIN_ST_POLL_OFF_INTERVAL),
        (29, MIN_ST_POLL_OFF_INTERVAL),
        (30, 30),
        (300, 300),
        (3600, 3600),
        (99999, MAX_ST_POLL_OFF_INTERVAL),
        ("120", 120),
    ],
)
def test_values_are_zero_or_clamped_to_the_range(given, used):
    assert clamp_st_poll_off_interval(given) == used


# --- the media player's gate --------------------------------------------------


def _clock(monkeypatch, start=10_000.0):
    now = [start]
    monkeypatch.setattr(mp.time, "monotonic", lambda: now[0])
    return now


def _device(off_interval, state=MediaPlayerState.OFF, ws_connected=False):
    device = object.__new__(SamsungTVDevice)
    device.hass = SimpleNamespace(data={})
    device._entry_id = "entry"
    device._ws = SimpleNamespace(is_connected=ws_connected)
    device._ws_was_connected = ws_connected  # no wake edge unless a test makes one
    device._st_auth_error_count = 0
    device._state = state
    device._st_poll_on_interval = 30
    device._st_poll_off_interval = off_interval
    device._st_last_poll = 0.0
    return device


def _polls_over(device, now, seconds, step=5):
    """Run the 5 s update cycle for `seconds` and count the cloud polls."""
    polls = 0
    for _ in range(seconds // step):
        polls += device._should_poll_st()
        now[0] += step
    return polls


def test_off_at_zero_never_polls_the_cloud(monkeypatch):
    now = _clock(monkeypatch)
    device = _device(ST_POLL_OFF_DISABLED)
    assert _polls_over(device, now, 24 * 3600, step=60) == 0


def test_off_at_300_polls_once_per_five_minutes(monkeypatch):
    now = _clock(monkeypatch)
    device = _device(300)
    assert device._should_poll_st() is True  # nothing polled yet
    now[0] += 299
    assert device._should_poll_st() is False
    now[0] += 1
    assert device._should_poll_st() is True
    # A day off at 300 s is 288 calls — not 2,880 as at the old fixed 30 s.
    device._st_last_poll = now[0]
    now[0] += 5
    assert _polls_over(device, now, 24 * 3600) == 288


def test_the_wake_edge_polls_even_at_zero(monkeypatch):
    now = _clock(monkeypatch)
    device = _device(ST_POLL_OFF_DISABLED)
    assert device._should_poll_st() is False
    device._ws = SimpleNamespace(is_connected=True)  # local WebSocket comes up
    assert device._should_poll_st() is True
    now[0] += 5
    assert device._should_poll_st() is False  # an edge, not a level


def test_on_still_follows_the_on_interval(monkeypatch):
    now = _clock(monkeypatch)
    device = _device(ST_POLL_OFF_DISABLED, state=MediaPlayerState.ON)
    assert _polls_over(device, now, 300) == 10  # every 30 s


# --- the SmartThings child sensors -------------------------------------------


def _child(monkeypatch, off_interval, powered_off=True):
    monkeypatch.setattr(sensor_mod, "st_backoff_active", lambda hass, eid: False)
    monkeypatch.setattr(sensor_mod, "_tv_powered_off", lambda hass, entry: powered_off)
    options = {} if off_interval is None else {CONF_ST_POLL_OFF_INTERVAL: off_interval}
    return SimpleNamespace(
        hass=None,
        _entry=SimpleNamespace(entry_id="entry", options=options),
        _st_last_poll=0.0,
    )


def _child_clock(monkeypatch, start=10_000.0):
    now = [start]
    monkeypatch.setattr(sensor_mod.time, "monotonic", lambda: now[0])
    return now


def test_child_sensors_do_not_poll_while_off_at_zero(monkeypatch):
    _child_clock(monkeypatch)
    entity = _child(monkeypatch, ST_POLL_OFF_DISABLED)
    assert sensor_mod._st_child_gate(entity) is False


def test_child_sensors_follow_the_off_interval(monkeypatch):
    now = _child_clock(monkeypatch)
    entity = _child(monkeypatch, 600)
    assert sensor_mod._st_child_gate(entity) is True
    now[0] += 599
    assert sensor_mod._st_child_gate(entity) is False
    now[0] += 1
    assert sensor_mod._st_child_gate(entity) is True


def test_child_sensors_default_to_300_when_unset(monkeypatch):
    now = _child_clock(monkeypatch)
    entity = _child(monkeypatch, None)
    assert sensor_mod._st_child_gate(entity) is True
    now[0] += 299
    assert sensor_mod._st_child_gate(entity) is False
    now[0] += 1
    assert sensor_mod._st_child_gate(entity) is True
