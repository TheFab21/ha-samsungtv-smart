"""The input list is asked for again while the TV has not given one.

``get.extsources`` was sent once per connection. On a 2026 Frame
(GQ55LS03HAUXZG, 26_PTM_FTV, firmware T-PTMHDEUC-0100-1245.5) the channel
opened about five seconds after the TV came on and stayed open for hours,
standby included. With HDMI4 on screen the current source read "TV/HDMI" all
that time, not the input's title, while a second connection got TV and HDMI4
listed at once. Nothing asked again: the periodic re-read is skipped while the
list is empty.

Seen at work once on that TV: five seconds after the channel opened there was no
list, it was asked for again, and the input's title was there two seconds later.
"""

import asyncio
import json

import pytest

from custom_components.samsungtv_smart.api import mobilebff as bff

SOURCES = [
    {"sourceId": "s/source.layer.tv@TV", "title": "TV", "currentSource": "false"},
    {
        "sourceId": "s/source.layer.hdmi@HDMI4",
        "title": "Game Console",
        "powerState": "1",
        "currentSource": "true",
    },
]


class _FakeWS:
    closed = False


@pytest.fixture(autouse=True)
def _no_wait(monkeypatch):
    monkeypatch.setattr(bff, "SOURCES_RETRY_DELAYS", (0, 0, 0, 0))


def _client(answer_on=None):
    """A connected client whose TV answers the nth get.extsources, if any."""
    client = bff.SamsungMobileBFF(None, "192.0.2.1", "t", lambda: True)
    client._ws = _FakeWS()
    sent = []

    async def send(request, *args, **kwargs):
        sent.append(request)
        if answer_on is not None and len(sent) == answer_on:
            data = {"id": "get.extsources", "seqId": None, "response": SOURCES}
            client._handle({"event": bff.EVENT, "data": json.dumps(data)})

    client._send = send
    return client, sent


def test_the_inputs_are_asked_for_again_until_the_tv_lists_them():
    client, sent = _client(answer_on=2)
    asyncio.run(client._ensure_sources())
    assert sent == ["get.extsources"] * 2
    assert [source.short_id for source in client.sources] == ["TV", "HDMI4"]


def test_nothing_is_asked_when_the_inputs_are_already_known():
    client, sent = _client()
    client.sources = bff.parse_sources(SOURCES)
    asyncio.run(client._ensure_sources())
    assert sent == []


def test_a_tv_that_never_lists_an_input_is_asked_a_bounded_number_of_times():
    # A Frame 2023 answers get.extsources with an empty list (#413).
    client, sent = _client()
    asyncio.run(client._ensure_sources())
    assert sent == ["get.extsources"] * len(bff.SOURCES_RETRY_DELAYS)


def test_asking_stops_once_the_channel_is_closed():
    client, sent = _client()
    client._ws = None
    asyncio.run(client._ensure_sources())
    assert sent == []


def test_a_new_connection_starts_asking_and_a_closed_one_stops(monkeypatch):
    client, _ = _client()
    seen = []

    async def ensure():
        seen.append("started")
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            seen.append("cancelled")
            raise

    class _WS:
        closed = True

        def __aiter__(self):
            return self

        async def __anext__(self):
            # Let the retry start, then end the connection.
            await asyncio.sleep(0)
            raise StopAsyncIteration

    async def connect(*args, **kwargs):
        return _WS()

    async def accepted(ws):
        return True

    async def nothing(*args, **kwargs):
        return None

    async def run():
        assert await client._session_once(8001) is True
        await asyncio.sleep(0)
        # Here, not after asyncio.run(): that cancels leftover tasks itself.
        assert seen == ["started", "cancelled"]

    client._session = type("_Session", (), {"ws_connect": staticmethod(connect)})()
    client._wait_connected = accepted
    client._ensure_app_tiles = nothing
    client._read_model_flags = nothing
    client.schedule_settings_rechecks = lambda: None
    client._ensure_sources = ensure
    asyncio.run(run())
