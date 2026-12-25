"""An error reply to select_image is an answer, but not a success (#572)."""

import pytest


def _reply(monkeypatch, art_client, data):
    async def fake_send(request_data, *a, **k):
        return data

    monkeypatch.setattr(art_client, "_send_art_request", fake_send)


async def test_a_refused_select_is_not_a_success(art_client, monkeypatch):
    _reply(monkeypatch, art_client, {"event": "error", "error_code": "-4"})
    assert await art_client.select_image("MY_F0008") is False
    assert art_client.last_select_error == "FILE_NOT_FOUND (-4)"


@pytest.mark.parametrize(
    ("data", "expected"),
    [(None, False), ({"content_id": "MY_F0008", "is_shown": "Yes"}, True)],
)
async def test_silence_and_success_carry_no_refusal(
    art_client, monkeypatch, data, expected
):
    art_client.last_select_error = "FILE_NOT_FOUND (-4)"  # from an earlier select
    _reply(monkeypatch, art_client, data)
    assert await art_client.select_image("MY_F0008") is expected
    assert art_client.last_select_error is None
