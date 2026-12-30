"""An upload and a thumbnail download never share the TV's art app (#581).

On a 2022 Frame (QE75LS03BAUXXC) an ``art_upload`` started while the Frame Art
sensor was downloading a thumbnail. The TV reset that download and answered
SYSTEM_FAIL; the direct ``get_thumbnail`` sent next, in the middle of the upload,
never got an answer. Its ten second timeout then held up ``select_image``.
"""

import asyncio

import pytest


@pytest.fixture
def steps(art_client, monkeypatch):
    """Record what reaches the TV; thumbnail requests get no answer."""
    import art

    log = []

    async def send(request, *args, **kwargs):
        log.append(request["request"])
        await asyncio.sleep(0.01)
        return None

    async def transfer(file, *args):
        log.append("upload starts")
        for _ in range(5):
            await asyncio.sleep(0.01)
        log.append(f"upload ends, breaker held: {art_client._upload_in_progress}")
        return "MY_F0001"

    monkeypatch.setattr(art_client, "_send_art_request", send)
    monkeypatch.setattr(art_client, "_upload_locked", transfer)
    monkeypatch.setattr(
        art._image_prep, "normalise_for_frame", lambda data, *args: (data, ".jpg")
    )
    return log


UPLOAD = ["upload starts", "upload ends, breaker held: True"]


async def test_an_upload_goes_between_the_two_thumbnail_requests(art_client, steps):
    thumbnail = asyncio.create_task(art_client.get_thumbnail("MY_F0016"))
    await asyncio.sleep(0)  # its first request is on its way
    assert await art_client.upload(b"\xff\xd8\xffphoto") == "MY_F0001"
    assert await thumbnail is None
    assert steps == ["get_thumbnail_list", *UPLOAD, "get_thumbnail"]


async def test_a_thumbnail_waits_for_the_upload_to_end(art_client, steps):
    upload = asyncio.create_task(art_client.upload(b"\xff\xd8\xffphoto"))
    while not steps:
        await asyncio.sleep(0)
    await art_client.get_thumbnail("MY_F0016")
    await art_client.get_thumbnail_list([{"content_id": "MY_F0016"}])
    assert await upload == "MY_F0001"
    assert steps[:2] == UPLOAD
    assert "get_thumbnail" in steps


async def test_two_uploads_follow_each_other_with_the_breaker_held(art_client, steps):
    await asyncio.gather(
        art_client.upload(b"\xff\xd8\xffone"), art_client.upload(b"\xff\xd8\xfftwo")
    )
    assert steps == UPLOAD * 2
    assert art_client._upload_in_progress is False


async def test_a_failed_upload_lets_the_thumbnails_through(
    art_client, steps, monkeypatch
):
    async def broken(*args):
        raise RuntimeError("socket")

    monkeypatch.setattr(art_client, "_upload_locked", broken)
    with pytest.raises(RuntimeError):
        await art_client.upload(b"\xff\xd8\xffphoto")
    await asyncio.wait_for(art_client.get_thumbnail("MY_F0016"), 5)
    assert steps == ["get_thumbnail_list", "get_thumbnail"]
