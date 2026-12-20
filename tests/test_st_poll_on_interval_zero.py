"""`st_poll_on_interval: 0` polls SmartThings only when the TV comes on (#490).

`use_st_status_info` / `use_st_channel_info` decide whether the polled data is
used, not whether SmartThings is called, and the same poll feeds the source,
picture mode and sound mode, so it cannot simply be cut. Instead 0 becomes a
valid on-interval meaning "no periodic poll while on": SmartThings is read once
each time the TV is on again — after a power-on (the local wake edge) or after
leaving Art Mode, which a Frame does without a wake edge — and again only if
that read failed. The ~1/min refresh command is skipped, and the SmartThings
child sensors and the power coordinator follow the same rule.
"""

import asyncio
from datetime import timedelta
from types import SimpleNamespace

import pytest

from custom_components.samsungtv_smart import media_player as mp
from custom_components.samsungtv_smart import sensor as sensor_mod
from custom_components.samsungtv_smart.const import (
    CONF_ST_POLL_OFF_INTERVAL,
    CONF_ST_POLL_ON_INTERVAL,
    DEFAULT_ST_POLL_ON_INTERVAL,
    MAX_ST_POLL_ON_INTERVAL,
    MIN_ST_POLL_ON_INTERVAL,
    ST_POLL_ON_DISABLED,
    ST_POLL_ON_RETRY,
    ST_POLL_ON_RETRY_MAX,
    clamp_st_poll_on_interval,
    st_poll_on_retry_delay,
)
from custom_components.samsungtv_smart.media_player import SamsungTVDevice
from homeassistant.components.media_player import MediaPlayerState

# --- the option's values ------------------------------------------------------


def test_the_default_is_unchanged():
    assert DEFAULT_ST_POLL_ON_INTERVAL == 30
    assert ST_POLL_ON_DISABLED == 0


@pytest.mark.parametrize(
    ("given", "used"),
    [
        (0, ST_POLL_ON_DISABLED),
        (-1, ST_POLL_ON_DISABLED),
        (1, MIN_ST_POLL_ON_INTERVAL),
        (4, MIN_ST_POLL_ON_INTERVAL),
        (5, 5),
        (30, 30),
        (600, 600),
        (99999, MAX_ST_POLL_ON_INTERVAL),
        ("45", 45),
    ],
)
def test_values_are_zero_or_clamped_to_the_range(given, used):
    assert clamp_st_poll_on_interval(given) == used


def test_failed_reads_back_off_up_to_a_cap():
    delays = [st_poll_on_retry_delay(n) for n in range(0, 8)]
    assert delays == [30, 30, 60, 120, 240, 480, 600, 600]
    assert ST_POLL_ON_RETRY_MAX == 600


# --- the media player's gate --------------------------------------------------


def _clock(monkeypatch, start=10_000.0):
    now = [start]
    monkeypatch.setattr(mp.time, "monotonic", lambda: now[0])
    return now


def _device(on_interval, state=MediaPlayerState.ON, ws_connected=True, art=False):
    device = object.__new__(SamsungTVDevice)
    device.hass = SimpleNamespace(data={})
    device._entry_id = "entry"
    device._ws = SimpleNamespace(is_connected=ws_connected)
    device._ws_was_connected = ws_connected  # no wake edge unless a test makes one
    device._st_auth_error_count = 0
    device._state = state
    device._st_poll_on_interval = on_interval
    device._st_poll_off_interval = 300
    device._st_last_poll = 0.0
    device._st_on_read_pending = True
    device._st_on_read_failures = 0
    device.art = art
    device._art_mode_is_on = lambda: device.art
    return device


def _polls_over(device, now, seconds, step=5):
    """Run the 5 s update cycle for `seconds` and count the cloud polls."""
    polls = 0
    for _ in range(seconds // step):
        polls += device._should_poll_st()
        now[0] += step
    return polls


def test_on_at_zero_reads_once_then_never_periodically(monkeypatch):
    now = _clock(monkeypatch)
    device = _device(ST_POLL_ON_DISABLED)
    # One read owed after start-up with the TV already on, then none.
    assert _polls_over(device, now, 6 * 3600) == 1


def test_on_at_zero_reads_at_the_wake_edge_and_not_again(monkeypatch):
    now = _clock(monkeypatch)
    device = _device(
        ST_POLL_ON_DISABLED, state=MediaPlayerState.OFF, ws_connected=False
    )
    device._st_poll_off_interval = 0
    assert device._should_poll_st() is False
    device._ws = SimpleNamespace(is_connected=True)  # the TV comes on
    assert device._should_poll_st() is True  # the wake edge
    device._state = MediaPlayerState.ON
    now[0] += 5
    assert _polls_over(device, now, 3600) == 0  # the edge read was that read


def test_leaving_art_mode_reads_once_without_a_wake_edge(monkeypatch):
    now = _clock(monkeypatch)
    device = _device(ST_POLL_ON_DISABLED, state=MediaPlayerState.OFF, art=True)
    device._st_on_read_pending = False
    device._st_poll_off_interval = 0
    now[0] += 60
    assert device._should_poll_st() is False  # art, off-interval 0
    device.art = False
    device._state = MediaPlayerState.ON  # Frame leaves art: WebSocket stayed up
    now[0] += 5
    assert device._should_poll_st() is True
    now[0] += 5
    assert _polls_over(device, now, 3600) == 0


def test_a_failed_read_is_retried_with_a_growing_back_off(monkeypatch):
    now = _clock(monkeypatch)
    device = _device(ST_POLL_ON_DISABLED)
    assert device._should_poll_st() is True
    device._note_st_read_result(False)  # what _async_update does on a failure
    now[0] += ST_POLL_ON_RETRY - 5
    assert device._should_poll_st() is False
    now[0] += 5
    assert device._should_poll_st() is True  # 1st retry after 30 s
    device._note_st_read_result(False)
    now[0] += 55
    assert device._should_poll_st() is False
    now[0] += 5
    assert device._should_poll_st() is True  # 2nd retry after 60 s
    device._note_st_read_result(True)
    assert device._st_on_read_failures == 0
    now[0] += 3600
    assert device._should_poll_st() is False  # read done, nothing owed


def test_a_read_result_changes_nothing_with_an_interval():
    device = _device(30)
    device._st_on_read_pending = False
    device._note_st_read_result(False)
    assert device._st_on_read_pending is False
    assert device._st_on_read_failures == 0


def test_a_nonzero_on_interval_is_unchanged(monkeypatch):
    now = _clock(monkeypatch)
    device = _device(30)
    assert _polls_over(device, now, 300) == 10  # every 30 s


def test_the_off_interval_still_applies_with_on_at_zero(monkeypatch):
    now = _clock(monkeypatch)
    device = _device(
        ST_POLL_ON_DISABLED, state=MediaPlayerState.OFF, ws_connected=False
    )
    assert _polls_over(device, now, 3600, step=60) == 12  # every 300 s


# --- the refresh command -----------------------------------------------------


class _FakeST:
    def __init__(self):
        self.calls = []

    async def async_device_update(self, use_channel_info, allow_refresh=True):
        self.calls.append(allow_refresh)


def _st_update_device(monkeypatch, on_interval, allow=True):
    monkeypatch.setattr(mp, "report_smartthings_access", lambda *a, **k: None)
    device = object.__new__(SamsungTVDevice)
    device.hass = None
    device._entry_id = "entry"
    device._name = "tv"
    device._st = _FakeST()
    device._use_channel_info = True
    device._st_poll_on_interval = on_interval
    device._st_last_exc = None
    device._st_auth_error_count = 0
    device._allow_st_refresh = lambda: allow
    device._clear_st_account_error = lambda: None
    return device


def test_the_refresh_command_is_skipped_at_zero(monkeypatch):
    device = _st_update_device(monkeypatch, ST_POLL_ON_DISABLED)
    assert asyncio.run(device._async_st_update()) is True
    assert device._st.calls == [False]


def test_the_refresh_command_still_runs_with_an_interval(monkeypatch):
    device = _st_update_device(monkeypatch, 30)
    assert asyncio.run(device._async_st_update()) is True
    assert device._st.calls == [True]


def test_the_refresh_gate_still_applies_with_an_interval(monkeypatch):
    device = _st_update_device(monkeypatch, 30, allow=False)
    asyncio.run(device._async_st_update())
    assert device._st.calls == [False]


# --- the SmartThings child sensors -------------------------------------------


def _child(monkeypatch, on_interval, state, off_interval=None, backoff=None):
    """`state` is a one-item list: "on", "off" or "art"."""
    backoff = backoff or [False]
    monkeypatch.setattr(sensor_mod, "st_backoff_active", lambda hass, eid: backoff[0])
    monkeypatch.setattr(
        sensor_mod, "_tv_powered_off", lambda hass, entry: state[0] == "off"
    )
    monkeypatch.setattr(
        sensor_mod, "_tv_in_art_mode", lambda hass, entry: state[0] == "art"
    )
    options = {} if on_interval is None else {CONF_ST_POLL_ON_INTERVAL: on_interval}
    if off_interval is not None:
        options[CONF_ST_POLL_OFF_INTERVAL] = off_interval
    return SimpleNamespace(
        hass=None,
        _entry=SimpleNamespace(entry_id="entry", options=options),
        _st_last_poll=0.0,
    )


def _child_clock(monkeypatch, start=10_000.0):
    now = [start]
    monkeypatch.setattr(sensor_mod.time, "monotonic", lambda: now[0])
    return now


def test_child_sensors_poll_once_then_stop_while_on_at_zero(monkeypatch):
    now = _child_clock(monkeypatch)
    entity = _child(monkeypatch, ST_POLL_ON_DISABLED, ["on"])
    assert sensor_mod._st_child_gate(entity) is True  # nothing read yet
    for _ in range(100):
        now[0] += 60
        assert sensor_mod._st_child_gate(entity) is False


def test_child_sensors_read_again_when_the_tv_comes_on(monkeypatch):
    now = _child_clock(monkeypatch)
    state = ["on"]
    entity = _child(monkeypatch, ST_POLL_ON_DISABLED, state)
    assert sensor_mod._st_child_gate(entity) is True
    now[0] += 60
    state[0] = "off"  # the off keepalive (default 300 s) applies
    assert sensor_mod._st_child_gate(entity) is False
    now[0] += 300
    assert sensor_mod._st_child_gate(entity) is True
    now[0] += 10
    state[0] = "on"
    assert sensor_mod._st_child_gate(entity) is True  # one read at power-on
    now[0] += 60
    assert sensor_mod._st_child_gate(entity) is False


def test_child_sensors_read_again_when_art_mode_ends(monkeypatch):
    now = _child_clock(monkeypatch)
    state = ["on"]
    entity = _child(monkeypatch, ST_POLL_ON_DISABLED, state, off_interval=0)
    assert sensor_mod._st_child_gate(entity) is True
    now[0] += 60
    state[0] = "art"
    assert sensor_mod._st_child_gate(entity) is False  # art = off, keepalive 0
    now[0] += 60
    state[0] = "on"
    assert sensor_mod._st_child_gate(entity) is True
    now[0] += 60
    assert sensor_mod._st_child_gate(entity) is False


def test_child_sensors_in_art_at_zero_follow_the_off_interval(monkeypatch):
    now = _child_clock(monkeypatch)
    entity = _child(monkeypatch, ST_POLL_ON_DISABLED, ["art"], off_interval=600)
    assert sensor_mod._st_child_gate(entity) is True
    now[0] += 599
    assert sensor_mod._st_child_gate(entity) is False
    now[0] += 1
    assert sensor_mod._st_child_gate(entity) is True


def test_a_failed_child_read_is_retried(monkeypatch):
    now = _child_clock(monkeypatch)
    entity = _child(monkeypatch, ST_POLL_ON_DISABLED, ["on"])
    assert sensor_mod._st_child_gate(entity) is True
    sensor_mod._st_child_read_failed(entity)
    now[0] += ST_POLL_ON_RETRY - 1
    assert sensor_mod._st_child_gate(entity) is False
    now[0] += 1
    assert sensor_mod._st_child_gate(entity) is True
    now[0] += 60
    assert sensor_mod._st_child_gate(entity) is False


def test_a_power_cycle_during_a_backoff_is_not_forgotten(monkeypatch):
    now = _child_clock(monkeypatch)
    state, backoff = ["on"], [False]
    entity = _child(monkeypatch, ST_POLL_ON_DISABLED, state, backoff=backoff)
    assert sensor_mod._st_child_gate(entity) is True
    backoff[0] = True  # quota used up, say
    for phase in ("off", "on"):
        state[0] = phase
        now[0] += 60
        assert sensor_mod._st_child_gate(entity) is False
    backoff[0] = False
    now[0] += 60
    assert sensor_mod._st_child_gate(entity) is True  # the owed read
    now[0] += 60
    assert sensor_mod._st_child_gate(entity) is False


def test_repeated_child_failures_back_off(monkeypatch):
    now = _child_clock(monkeypatch)
    entity = _child(monkeypatch, ST_POLL_ON_DISABLED, ["on"])
    assert sensor_mod._st_child_gate(entity) is True
    sensor_mod._st_child_read_failed(entity)
    now[0] += 30
    assert sensor_mod._st_child_gate(entity) is True
    sensor_mod._st_child_read_failed(entity)  # 2nd failure: 60 s
    now[0] += 59
    assert sensor_mod._st_child_gate(entity) is False
    now[0] += 1
    assert sensor_mod._st_child_gate(entity) is True
    sensor_mod._st_child_read_ok(entity)
    assert entity._st_retry_failures == 0


def test_child_sensors_keep_the_on_interval_when_set(monkeypatch):
    now = _child_clock(monkeypatch)
    entity = _child(monkeypatch, 60, ["on"])
    assert sensor_mod._st_child_gate(entity) is True
    now[0] += 59
    assert sensor_mod._st_child_gate(entity) is False
    now[0] += 1
    assert sensor_mod._st_child_gate(entity) is True


# --- the power coordinator ---------------------------------------------------


def test_the_power_coordinator_never_gets_a_zero_update_interval():
    entry = SimpleNamespace(options={CONF_ST_POLL_ON_INTERVAL: 0})
    assert sensor_mod._power_update_interval(entry) == timedelta(
        seconds=DEFAULT_ST_POLL_ON_INTERVAL
    )
    entry = SimpleNamespace(options={CONF_ST_POLL_ON_INTERVAL: 120})
    assert sensor_mod._power_update_interval(entry) == timedelta(seconds=120)


class _Value:
    def __init__(self, value):
        self.value = value


class _Client:
    def __init__(self, coord, fail):
        self.coord = coord
        self.fail = fail

    async def get_device_status(self, device_id):
        self.coord.fetches += 1
        if self.fail[0]:
            raise RuntimeError("cloud hiccup")
        report = {"powerConsumption": _Value({"power": 95})}
        return {"main": {"powerConsumptionReport": report}}


def _coordinator(monkeypatch, on_interval, state, off_interval=300, fail=None):
    monkeypatch.setattr(sensor_mod, "st_backoff_active", lambda hass, eid: False)
    monkeypatch.setattr(sensor_mod, "set_st_backoff", lambda *a, **k: None)
    monkeypatch.setattr(
        sensor_mod, "_tv_powered_off", lambda hass, entry: state[0] == "off"
    )
    monkeypatch.setattr(
        sensor_mod, "_tv_in_art_mode", lambda hass, entry: state[0] == "art"
    )
    coord = object.__new__(sensor_mod.SmartThingsPowerCoordinator)
    coord.hass = None
    coord._entry = SimpleNamespace(
        entry_id="entry",
        options={
            CONF_ST_POLL_ON_INTERVAL: on_interval,
            CONF_ST_POLL_OFF_INTERVAL: off_interval,
        },
    )
    coord.device_id = "dev"
    coord._device_name = "tv"
    coord._st_last_poll = 0.0
    coord._st_read_pending = True
    coord._st_retry_at = 0.0
    coord._st_retry_failures = 0
    coord.data = {"power": 80}
    coord.logger = SimpleNamespace(debug=lambda *a, **k: None)
    coord.fetches = 0
    fail = fail or [False]

    async def _client():
        return _Client(coord, fail)

    coord._get_st_client = _client
    return coord


def _tick(coord):
    data = asyncio.run(coord._async_update_data())
    coord.data = data
    return data


def test_the_power_coordinator_reads_once_then_keeps_the_value(monkeypatch):
    coord = _coordinator(monkeypatch, ST_POLL_ON_DISABLED, ["on"])
    assert _tick(coord)["power"] == 95  # the success path, parsed
    for _ in range(10):
        _tick(coord)
    assert coord.fetches == 1


def test_the_power_coordinator_reads_again_after_a_power_cycle(monkeypatch):
    state = ["on"]
    coord = _coordinator(monkeypatch, ST_POLL_ON_DISABLED, state)
    _tick(coord)
    state[0] = "off"
    _tick(coord)
    state[0] = "on"
    _tick(coord)
    _tick(coord)
    assert coord.fetches == 2


@pytest.mark.parametrize("off_interval", [0, 3600])
def test_the_power_coordinator_reads_again_after_art_mode(monkeypatch, off_interval):
    state = ["on"]
    coord = _coordinator(
        monkeypatch, ST_POLL_ON_DISABLED, state, off_interval=off_interval
    )
    _tick(coord)
    state[0] = "art"  # not polled (0) or throttled (3600 s since the last read)
    _tick(coord)
    assert coord.fetches == 1
    state[0] = "on"
    _tick(coord)
    _tick(coord)
    assert coord.fetches == 2


def test_a_failed_power_read_is_retried(monkeypatch):
    now = [10_000.0]
    monkeypatch.setattr(sensor_mod.time, "monotonic", lambda: now[0])
    fail = [True]
    coord = _coordinator(monkeypatch, ST_POLL_ON_DISABLED, ["on"], fail=fail)
    _tick(coord)
    assert coord.fetches == 1
    now[0] += ST_POLL_ON_RETRY - 1
    _tick(coord)
    assert coord.fetches == 1  # not before the retry interval
    now[0] += 1
    _tick(coord)
    assert coord.fetches == 2  # 1st retry after 30 s, fails again
    now[0] += 59
    _tick(coord)
    assert coord.fetches == 2  # 2nd retry waits 60 s
    fail[0] = False
    now[0] += 1
    assert _tick(coord)["power"] == 95
    assert coord._st_retry_failures == 0
    now[0] += 3600
    _tick(coord)
    assert coord.fetches == 3


def test_the_power_coordinator_polls_every_tick_with_an_interval(monkeypatch):
    coord = _coordinator(monkeypatch, 30, ["on"])
    for _ in range(3):
        _tick(coord)
    assert coord.fetches == 3


class _MediaPlayerST:
    """The media player's SmartThingsTV, as the coordinator sees it."""

    def __init__(self, device_id, power, at):
        self.device_id = device_id
        report = {"powerConsumption": _Value({"power": power})}
        self.last_status = {"main": {"powerConsumptionReport": report}}
        self.last_status_at = at


def _share(coord, st_tv):
    coord.hass = SimpleNamespace(
        data={sensor_mod.DOMAIN: {"entry": {sensor_mod.DATA_ST_STATUS: st_tv}}}
    )


def test_the_power_coordinator_reuses_the_media_players_fresh_read(monkeypatch):
    now = [10_000.0]
    monkeypatch.setattr(sensor_mod.time, "monotonic", lambda: now[0])
    coord = _coordinator(monkeypatch, 30, ["on"])
    _share(coord, _MediaPlayerST("dev", 120, at=now[0] - 10))
    assert _tick(coord)["power"] == 120  # taken from the media player's read
    assert coord.fetches == 0


def test_a_stale_shared_read_is_not_reused(monkeypatch):
    now = [10_000.0]
    monkeypatch.setattr(sensor_mod.time, "monotonic", lambda: now[0])
    coord = _coordinator(monkeypatch, 30, ["on"])
    _share(coord, _MediaPlayerST("dev", 120, at=now[0] - 31))  # older than a cycle
    assert _tick(coord)["power"] == 95
    assert coord.fetches == 1


def test_a_read_of_another_device_is_not_reused(monkeypatch):
    now = [10_000.0]
    monkeypatch.setattr(sensor_mod.time, "monotonic", lambda: now[0])
    coord = _coordinator(monkeypatch, 30, ["on"])
    _share(coord, _MediaPlayerST("other", 120, at=now[0]))
    assert _tick(coord)["power"] == 95
    assert coord.fetches == 1


def test_no_media_player_read_yet_falls_back_to_the_cloud(monkeypatch):
    coord = _coordinator(monkeypatch, 30, ["on"])
    st_tv = _MediaPlayerST("dev", 120, at=0.0)
    st_tv.last_status = None
    _share(coord, st_tv)
    assert _tick(coord)["power"] == 95
    assert coord.fetches == 1
