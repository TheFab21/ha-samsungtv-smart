"""A 2019 Frame answers set_artmode_status with art_mode_changed + 'value' (#507).

The broadcast carries the state in 'status'. A QE49LS03R (art API 0.97)
answers our own set_artmode_status write with an ``art_mode_changed`` event
that carries the new state in 'value' and echoes our request id. Reading
'status' alone turned that reply into art_mode False ~5 s after art was turned
on, and with no IP Control or SmartThings nothing corrected it for hours.
"""

import json

import pytest


def _d2d(art, inner: dict) -> tuple[str, dict]:
    return art.D2D_SERVICE_MESSAGE_EVENT, {
        "event": art.D2D_SERVICE_MESSAGE_EVENT,
        "data": json.dumps(inner),
    }


@pytest.mark.parametrize(
    ("inner", "expected"),
    [
        # The broadcast, read as before.
        ({"event": "art_mode_changed", "status": "on"}, True),
        ({"event": "art_mode_changed", "status": "off"}, False),
        # The 2019 Frame's reply to our write (#507).
        ({"id": "e9ba032e", "event": "art_mode_changed", "value": "on"}, True),
        ({"id": "048f0d46", "event": "art_mode_changed", "value": "off"}, False),
    ],
)
async def test_art_mode_changed_reads_status_or_value(art_client, inner, expected):
    import art

    art_client.art_mode = not expected
    event, response = _d2d(art, inner)
    await art_client._process_event(event, response)
    assert art_client.art_mode is expected


async def test_value_reply_does_not_undo_the_broadcast(art_client):
    """The exact #507 sequence: broadcast 'on', then the 'value' reply."""
    import art

    for inner in (
        {"event": "art_mode_changed", "status": "on"},
        {"id": "e9ba032e", "event": "art_mode_changed", "value": "on"},
    ):
        event, response = _d2d(art, inner)
        await art_client._process_event(event, response)
    assert art_client.art_mode is True
    assert art_client.art_mode_last_broadcast[0] is True
