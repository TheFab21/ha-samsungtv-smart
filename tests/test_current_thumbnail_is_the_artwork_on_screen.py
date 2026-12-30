"""current.jpg shows the artwork on screen, or nothing.

Seen on a 2023 Frame: the TV had moved to another Art Store artwork whose
thumbnail it was slow to serve. Home Assistant kept showing the previous artwork,
and the identification described that one under the new artwork's id.
"""

import asyncio
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.samsungtv_smart import art_identify, sensor
from custom_components.samsungtv_smart.api import art
from custom_components.samsungtv_smart.art_files import art_dir

ENTRY = "tv"
OLD, NEW = "SAM-S1", "SAM-S2"


class _Hass:
    """Enough of Home Assistant for files, tasks and URLs."""

    def __init__(self, path):
        self.config = SimpleNamespace(path=lambda *p: os.path.join(path, *p))
        self.data = {}
        self.tasks = []

    async def async_add_executor_job(self, func, *args):
        return func(*args)

    def async_create_background_task(self, coro, _name):
        self.tasks.append(coro)


@pytest.fixture
def ha(tmp_path):
    return _Hass(str(tmp_path))


def _file(ha, *parts):
    return art_dir(ha, ENTRY, *parts)


def _write(ha, data, *parts):
    path = _file(ha, *parts)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def _read(ha, *parts):
    try:
        with open(_file(ha, *parts), "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None


@pytest.fixture
def coordinator(ha):
    """A coordinator that shows OLD, on a TV that now shows NEW."""
    c = object.__new__(sensor.FrameArtCoordinator)
    c._hass = ha
    c._entry = SimpleNamespace(entry_id=ENTRY)
    c._log = sensor._LOGGER
    c._art_api = SimpleNamespace(get_thumbnail=AsyncMock(return_value=None))
    c._last_content_id = NEW
    c._current_thumbnail_content_id = OLD
    c._placeholder_content_id = None
    c._thumbnail_fetching = set()
    c._thumbnail_failures = 0
    c._thumbnail_backoff_until = None
    c._store_retry_content_id = c._store_retry_at = None
    c._store_retry_count = 0
    c.data = {"art_mode": "on", "current_thumbnail_url": "old"}
    c.async_set_updated_data = lambda data: setattr(c, "data", data)
    _write(ha, b"old", "current.jpg")
    return c


def test_the_previous_picture_goes_while_the_new_one_is_awaited(ha, coordinator):
    asyncio.run(coordinator._fetch_and_save_thumbnail(NEW))
    assert _read(ha, "current.jpg") is None
    assert coordinator.data["current_thumbnail_url"] is None
    assert not coordinator._has_thumbnail_for(NEW)


def test_the_new_picture_is_published_as_soon_as_it_is_there(ha, coordinator):
    coordinator._art_api.get_thumbnail.return_value = b"new"
    asyncio.run(coordinator._fetch_and_save_thumbnail(NEW))
    assert _read(ha, "current.jpg") == _read(ha, "store", f"{NEW}.jpg") == b"new"
    assert "current.jpg" in coordinator.data["current_thumbnail_url"]
    assert coordinator._has_thumbnail_for(NEW)


def test_a_saved_copy_replaces_the_picture_without_a_request(ha, coordinator):
    _write(ha, b"new", "store", f"{NEW}.jpg")
    asyncio.run(coordinator._fetch_and_save_thumbnail(NEW))
    assert _read(ha, "current.jpg") == b"new"
    coordinator._art_api.get_thumbnail.assert_not_awaited()


@pytest.mark.parametrize("data", [b"late", None])
def test_a_late_answer_leaves_the_artwork_now_on_screen(ha, coordinator, data):
    async def _slow(_content_id):
        # The TV moves on to a third artwork, already saved, during the download.
        coordinator._last_content_id = "MY_F0003"
        coordinator._current_thumbnail_content_id = "MY_F0003"
        _write(ha, b"third", "current.jpg")
        return data

    coordinator._art_api.get_thumbnail = _slow
    asyncio.run(coordinator._fetch_and_save_thumbnail(NEW))
    assert _read(ha, "current.jpg") == b"third"
    assert _read(ha, "store", f"{NEW}.jpg") == data
    assert coordinator._current_thumbnail_content_id == "MY_F0003"
    assert coordinator._store_retry_content_id is None


def test_a_fetch_is_not_started_twice(coordinator):
    async def _two():
        gate = asyncio.Event()
        calls = []

        async def _slow(content_id):
            calls.append(content_id)
            await gate.wait()
            return b"new"

        coordinator._art_api.get_thumbnail = _slow
        first = asyncio.create_task(coordinator._fetch_and_save_thumbnail(NEW))
        await asyncio.sleep(0)
        await coordinator._fetch_and_save_thumbnail(NEW)
        gate.set()
        await first
        return calls

    assert asyncio.run(_two()) == [NEW]
    assert coordinator._thumbnail_fetching == set()


def test_the_retries_of_a_thumbnail_the_tv_never_serves_space_out(
    monkeypatch, coordinator
):
    monkeypatch.setattr(sensor, "time", SimpleNamespace(time=lambda: 1000))
    waits = []
    for _ in range(6):
        asyncio.run(coordinator._fetch_and_save_thumbnail(NEW))
        waits.append(coordinator._store_retry_at - 1000)
    assert waits == [30, 60, 120, 240, 300, 300]


def test_with_downloads_off_a_saved_copy_is_used_or_nothing(ha, coordinator):
    for content_id, saved in (("SAM-S3", b"three"), ("SAM-S4", None)):
        if saved:
            _write(ha, saved, "store", f"{content_id}.jpg")
        coordinator._follow_with_saved_thumbnail(content_id)
        coordinator._follow_with_saved_thumbnail(content_id)
        (task,) = ha.tasks
        ha.tasks.clear()
        asyncio.run(task)
        assert _read(ha, "current.jpg") == saved
    coordinator._art_api.get_thumbnail.assert_not_awaited()


def test_one_attempt_leaves_time_for_the_direct_request():
    # Content list 5 s, list request 15 s, direct request 10 s.
    assert sensor.THUMBNAIL_FETCH_TIMEOUT > 5 + 15 + 10


# --- Identification -------------------------------------------------------


def _identify(monkeypatch, ha, content_id, *, cached=None, force=False):
    monkeypatch.setattr(art_identify, "async_get_clientsession", lambda _hass: None)
    pipeline = AsyncMock(side_effect=lambda *a, **k: {"image": a[4]})
    monkeypatch.setattr(art_identify, "async_identify", pipeline)
    entry = SimpleNamespace(
        entry_id=ENTRY,
        data={
            art_identify.CONF_ART_IDENTIFY_ENABLE: True,
            art_identify.CONF_ART_IDENTIFY_PERSONAL: True,
            art_identify.CONF_ART_VISION_API_KEY: "v",
            art_identify.CONF_ART_LLM_API_KEY: "l",
        },
    )
    cache = SimpleNamespace(async_load=AsyncMock(), get=lambda _key: cached)
    return asyncio.run(
        art_identify.async_identify_for_entry(
            ha, entry, content_id, cache=cache, force=force
        )
    )


def test_the_identification_never_reads_another_artworks_picture(monkeypatch, ha):
    _write(ha, b"old", "current.jpg")
    assert "thumbnail not available" in _identify(monkeypatch, ha, NEW)["error"]
    _write(ha, b"new", "store", f"{NEW}.jpg")
    assert _identify(monkeypatch, ha, NEW)["image"] == b"new"
    _write(ha, b"mine", "personal", "MY_F0001.jpg")
    assert _identify(monkeypatch, ha, "MY_F0001")["image"] == b"mine"


def test_a_known_artwork_needs_no_picture(monkeypatch, ha):
    known = {"title": "Known"}
    assert _identify(monkeypatch, ha, NEW, cached=known)["title"] == "Known"
    # A forced run asks again, so it does need one.
    assert "error" in _identify(monkeypatch, ha, NEW, cached=known, force=True)


def test_the_identification_waits_for_the_thumbnail(monkeypatch):
    results = [{"error": "thumbnail not available yet"}] * 3
    monkeypatch.setattr(
        art_identify, "async_identify_for_entry", AsyncMock(side_effect=results)
    )
    monkeypatch.setattr(art_identify, "get_shared_cache", lambda *_a: None)
    meta = object.__new__(sensor.FrameArtMetadataSensor)
    meta._entry_id = ENTRY
    meta.hass = SimpleNamespace(
        config_entries=SimpleNamespace(async_get_entry=lambda _id: object())
    )
    meta._handled_content_id = meta._retried_content_id = None
    meta._attr_native_value = "Previous artwork"
    meta.async_write_ha_state = lambda: None
    scheduled = []
    meta._schedule_identify = scheduled.append
    for _ in range(3):
        asyncio.run(meta._async_run_identify(NEW))
        # Not handled: the next change of the Frame Art sensor tries again.
        assert meta._handled_content_id is None
    assert scheduled == [NEW]
    assert meta._attr_native_value is None
    assert meta._attr_extra_state_attributes == {"content_id": NEW}


# --- The list request -----------------------------------------------------


@pytest.mark.parametrize(("content_id", "learned"), [(NEW, False), ("MY_F0001", None)])
def test_the_direct_path_is_learned_from_an_art_store_thumbnail(
    monkeypatch, content_id, learned
):
    async def _get():
        reader = asyncio.StreamReader()
        header = b'{"fileLength": 3}'
        reader.feed_data(len(header).to_bytes(4, "big") + header + b"new")
        writer = SimpleNamespace(close=lambda: None, wait_closed=AsyncMock())
        monkeypatch.setattr(
            art.asyncio, "open_connection", AsyncMock(return_value=(reader, writer))
        )
        api = object.__new__(art.SamsungTVAsyncArt)
        api._log = sensor._LOGGER
        api._supports_thumbnail_list = None
        api._transfer_lock = asyncio.Lock()
        api._get_uuid = lambda: "u"
        api._get_thumbnail_via_list = AsyncMock(return_value=None)
        api._send_art_request = AsyncMock(
            return_value={"conn_info": '{"ip": "127.0.0.1", "port": 1}'}
        )
        assert await api.get_thumbnail(content_id) == b"new"
        return api._supports_thumbnail_list

    assert asyncio.run(_get()) is learned
