"""The TV answers its built-in artwork while it shows another one (#587).

A 2026 Frame Pro (QN55LS03HWFXZA) answered SAM-F0222 to all 40
get_current_artwork reads of a log, although it broadcast ``image_selected``
with the right content_id each time an artwork was shown.
"""

import json
from types import SimpleNamespace

import pytest

DEFAULT = {
    "event": "get_current_artwork",
    "content_id": "SAM-F0222",
    "matte_id": "modern_antique",
    "portrait_matte_id": "flexible_polar",
    "category_id": "DEFAULT_CATEGORY",
    "content_type": "artstore",
}


@pytest.fixture
def tv(art_client, monkeypatch):
    """The client, with a scripted answer to every request."""
    answers = {"get_current_artwork": DEFAULT}

    async def send(request, *args, **kwargs):
        art_client.sent.append(request["request"])
        return answers.get(request["request"])

    async def announce(event, **fields):
        await art_client._process_event(
            "d2d_service_message", {"data": json.dumps({"event": event, **fields})}
        )

    art_client.sent = []
    monkeypatch.setattr(art_client, "_send_art_request", send)
    return SimpleNamespace(api=art_client, answers=answers, announce=announce)


async def _shown(tv, content_id="MY_F0005", is_shown="Yes"):
    await tv.announce(
        "image_selected",
        content_id=content_id,
        matte_id="shadowbox_polar",
        portrait_matte_id="shadowbox_polar",
        is_shown=is_shown,
    )


async def test_the_announced_photo_wins_over_the_default(tv):
    await _shown(tv, "MY_F0012")
    await _shown(tv)
    for _ in range(3):
        current = await tv.api.get_current()
        assert current["content_id"] == "MY_F0005"
        assert current["matte_id"] == "shadowbox_polar"
        assert current["category_id"] == "MY-C0002"
        assert current["content_type"] == "myphoto"
    assert tv.api.artwork_report() == {
        "announced": "MY_F0005",
        "answered": "SAM-F0222",
    }


async def test_a_store_artwork_does_not_keep_the_default_category(tv):
    await _shown(tv, "SAM-S1002936")
    current = await tv.api.get_current()
    assert current["content_id"] == "SAM-S1002936"
    assert current["category_id"] is None
    assert current["content_type"] == "artstore"


async def test_nothing_announced_leaves_the_answer_alone(tv):
    assert await tv.api.get_current() == DEFAULT
    await _shown(tv, is_shown="No")
    assert await tv.api.get_current() == DEFAULT


async def test_the_default_artwork_really_shown_is_reported(tv):
    await _shown(tv)
    await _shown(tv, "SAM-F0222")
    assert await tv.api.get_current() == DEFAULT


async def test_any_other_answer_is_trusted(tv):
    await _shown(tv)
    other = {**DEFAULT, "content_id": "MY_F0009", "category_id": "MY-C0002"}
    tv.answers["get_current_artwork"] = other
    assert await tv.api.get_current() == other
    tv.answers["get_current_artwork"] = None
    assert await tv.api.get_current() is None


async def test_leaving_art_mode_or_deleting_the_photo_forgets_it(tv):
    await _shown(tv)
    await tv.announce("image_deleted", content_id="MY_F0009")
    assert (await tv.api.get_current())["content_id"] == "MY_F0005"
    await tv.announce("image_deleted", content_id="MY_F0005")
    assert await tv.api.get_current() == DEFAULT

    await _shown(tv)
    await tv.announce("art_mode_changed", status="on")
    assert (await tv.api.get_current())["content_id"] == "MY_F0005"
    await tv.announce("art_mode_changed", status="off")
    assert await tv.api.get_current() == DEFAULT


async def test_a_matte_change_is_followed(tv):
    await _shown(tv)
    await tv.announce("matte_changed", content_id="MY_F0009", matte_id="none")
    assert (await tv.api.get_current())["matte_id"] == "shadowbox_polar"
    await tv.announce("matte_changed", content_id="MY_F0005", matte_id="none")
    current = await tv.api.get_current()
    assert current["matte_id"] == "none"
    assert current["portrait_matte_id"] == "shadowbox_polar"


@pytest.mark.parametrize(
    ("answer", "expected"),
    [({"is_logged_in": "Yes"}, True), ({"is_logged_in": "No"}, False), (None, None)],
)
async def test_the_account_is_read_only_on_an_open_channel(tv, answer, expected):
    tv.answers["get_sso_login_status"] = answer
    assert await tv.api.is_account_signed_in() is None
    assert tv.api.sent == []  # a sleeping TV is not contacted

    tv.api._connected, tv.api._ws = True, SimpleNamespace(closed=False)
    assert await tv.api.is_account_signed_in() is expected
