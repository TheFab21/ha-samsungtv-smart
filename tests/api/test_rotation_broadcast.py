"""The orientation a rotation_changed broadcast carries is used as is.

It used to only force a get_current_rotation read, which is asked in Art Mode
only, so a TV turned on its mount while showing an input kept the old value.
Reading the broadcast is goarano's idea (#528).
"""

import json

import pytest


async def _broadcast(art_client, **data):
    await art_client._process_event("d2d_service_message", {"data": json.dumps(data)})


@pytest.mark.parametrize(
    ("status", "orientation"), [("2", "portrait"), (1, "landscape")]
)
async def test_the_broadcast_gives_the_orientation_once(
    art_client, status, orientation
):
    seen = []
    art_client.register_art_content_callback(
        lambda: seen.append(art_client.take_rotation_broadcast())
    )
    await _broadcast(
        art_client, event="rotation_changed", current_rotation_status=status
    )
    assert seen == [orientation]  # already there when the callback runs
    assert art_client.take_rotation_broadcast() is None


@pytest.mark.parametrize("data", [{}, {"current_rotation_status": "9"}])
async def test_an_unknown_status_gives_nothing(art_client, data):
    await _broadcast(art_client, event="rotation_changed", **data)
    assert art_client.take_rotation_broadcast() is None


async def test_other_broadcasts_give_nothing(art_client):
    await _broadcast(art_client, event="image_selected", content_id="SAM-1")
    assert art_client.take_rotation_broadcast() is None
