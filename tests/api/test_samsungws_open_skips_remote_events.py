"""Pairing waits for the TV's answer past the touch-remote events (#582).

A QE65Q95T (2020) sent, on port 8002: touchEnable, touchEnable, touchDisable,
touchEnable, and only then ms.channel.connect with the token. open() took the
first one as the answer and gave up.
"""

import json
from unittest.mock import MagicMock

import pytest

from custom_components.samsungtv_smart.api import samsungws
from custom_components.samsungtv_smart.api.samsungws import (
    ConnectionFailure,
    SamsungTVWS,
)

TOUCH = [
    {"event": f"ms.remote.{name}"}
    for name in ("touchEnable", "touchEnable", "touchDisable", "touchEnable")
]


def _connect(name="SEF0ZXN0"):  # "HAtest"
    client = {"id": "a", "deviceName": name, "isHost": False}
    return {
        "event": "ms.channel.connect",
        "data": {"id": "a", "token": "12345678", "clients": [client]},
    }


class _Socket:
    """Hands out the messages; ``step`` seconds pass before each one."""

    def __init__(self, clock, messages, step=0.0):
        self.clock, self.messages, self.step = clock, iter(messages), step
        self.timeouts = []
        self.closed = False

    def settimeout(self, timeout):
        self.timeouts.append(timeout)

    def recv(self):
        self.clock.now += self.step
        return json.dumps(next(self.messages))

    def close(self, **_kwargs):
        self.closed = True


@pytest.fixture
def tv(monkeypatch):
    clock = MagicMock(now=100.0)
    clock.monotonic = lambda: clock.now
    monkeypatch.setattr(samsungws, "time", clock)

    def make(messages, *, step=0.0, timeout=45):
        ws = SamsungTVWS("192.0.2.1", port=8002, timeout=timeout, name="HAtest")
        sock = _Socket(clock, messages, step)
        monkeypatch.setattr(
            samsungws.websocket, "create_connection", lambda *a, **k: sock
        )
        return ws, sock

    return make


@pytest.mark.parametrize("before", [[], TOUCH[:1], TOUCH])
def test_the_token_is_read_after_any_touch_remote_event(tv, before):
    ws, sock = tv([*before, _connect()])
    assert ws.open() is sock
    assert ws.token == "12345678"
    assert ws.connection is sock and not sock.closed
    assert sock.timeouts[-1] == 45  # back to the normal timeout for commands


def test_a_refusal_still_fails_at_once(tv):
    ws, sock = tv([TOUCH[0], {"event": "ms.channel.unauthorized"}, _connect()])
    with pytest.raises(ConnectionFailure, match="unauthorized"):
        ws.open()
    assert sock.closed and ws.connection is None


def test_connects_of_another_client_are_still_limited_to_three(tv):
    ws, sock = tv([_connect("b3RoZXI=")] * 3 + [_connect()])
    with pytest.raises(ConnectionFailure):
        ws.open()
    assert sock.closed


def test_events_without_an_answer_end_at_the_time_limit(tv):
    ws, sock = tv(TOUCH * 100, step=10)
    with pytest.raises(ConnectionFailure, match="within 45s"):
        ws.open()
    assert sock.timeouts == [45, 35, 25, 15, 5]
    assert sock.closed and ws.connection is None


def test_no_timeout_configured_sets_none(tv):
    ws, sock = tv([*TOUCH, _connect()], timeout=0)
    assert ws.open() is sock
    assert sock.timeouts == [None]
