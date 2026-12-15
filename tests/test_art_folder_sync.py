"""Folder sync mirrors a folder of images to the Frame's My Photos.

The plan (what to upload and delete) is a pure function, pinned case by case.
The pass itself runs against a fake art API: it must upload new files, delete
art whose file left the folder, put back art deleted on the TV, and never
delete anything when the folder or the TV's artwork list cannot be read (an
unmounted share or a TV that did not answer must not look like "empty").
"""

from datetime import datetime
import os
import shutil
import sys
from types import ModuleType, SimpleNamespace

from PIL import Image
import pytest

if "pysmartthings" not in sys.modules:
    pysmartthings = ModuleType("pysmartthings")

    class _Names:
        def __getattr__(self, name):
            return name

    pysmartthings.Attribute = _Names()
    pysmartthings.Capability = _Names()
    pysmartthings.Command = _Names()
    pysmartthings.SmartThings = object
    sys.modules["pysmartthings"] = pysmartthings

from custom_components.samsungtv_smart.api._image_prep import photo_date  # noqa: E402
from custom_components.samsungtv_smart.art_folder_sync import (  # noqa: E402
    ArtFolderSync,
    file_date,
    plan_sync,
    scan_folder,
)


def _rec(content_id, mtime=1.0, size=10):
    return {"content_id": content_id, "mtime": mtime, "size": size}


# --- plan_sync ---------------------------------------------------------------


def test_new_files_are_uploaded():
    plan = plan_sync({"b.jpg": [1.0, 10], "a.jpg": [1.0, 10]}, {}, set(), False)
    assert plan.upload == ["a.jpg", "b.jpg"]
    assert plan.delete == [] and plan.forget == []


def test_unchanged_files_do_nothing():
    plan = plan_sync({"a.jpg": [1.0, 10]}, {"a.jpg": _rec("MY_F1")}, {"MY_F1"}, False)
    assert (plan.upload, plan.delete, plan.forget) == ([], [], [])


def test_removed_file_deletes_its_art():
    plan = plan_sync({}, {"a.jpg": _rec("MY_F1")}, {"MY_F1"}, False)
    assert plan.delete == ["MY_F1"]
    assert plan.forget == ["a.jpg"]


def test_removed_file_whose_art_is_already_gone_is_just_forgotten():
    plan = plan_sync({}, {"a.jpg": _rec("MY_F1")}, set(), False)
    assert plan.delete == [] and plan.forget == ["a.jpg"]


def test_art_deleted_on_the_tv_is_uploaded_again():
    plan = plan_sync({"a.jpg": [1.0, 10]}, {"a.jpg": _rec("MY_F1")}, set(), False)
    assert plan.upload == ["a.jpg"] and plan.delete == []


@pytest.mark.parametrize("now", [[2.0, 10], [1.0, 11]])
def test_changed_file_replaces_its_art(now):
    plan = plan_sync({"a.jpg": now}, {"a.jpg": _rec("MY_F1")}, {"MY_F1"}, False)
    assert plan.upload == ["a.jpg"]
    assert plan.delete == ["MY_F1"]


BOX = (3840, 2160)


def test_changed_portrait_fill_uploads_a_portrait_again():
    # A record from before the option counts as "none".
    record = {**_rec("MY_F1"), "pixels": [3000, 4000]}
    plan = plan_sync(
        {"a.jpg": [1.0, 10]}, {"a.jpg": record}, {"MY_F1"}, False, "blur", BOX
    )
    assert plan.upload == ["a.jpg"] and plan.delete == ["MY_F1"]


def test_changed_portrait_fill_leaves_a_landscape_alone():
    record = {**_rec("MY_F1"), "pixels": [4000, 3000]}
    plan = plan_sync(
        {"a.jpg": [1.0, 10]}, {"a.jpg": record}, {"MY_F1"}, False, "blur", BOX
    )
    assert plan.upload == [] and plan.delete == []


def test_turning_fill_off_only_resends_filled_art():
    files = {"p.jpg": [1.0, 10], "l.jpg": [1.0, 10]}
    synced = {
        "p.jpg": {**_rec("MY_F1"), "pixels": [3000, 4000], "portrait_fill": "blur"},
        "l.jpg": {**_rec("MY_F2"), "pixels": [4000, 3000], "portrait_fill": "none"},
    }
    plan = plan_sync(files, synced, {"MY_F1", "MY_F2"}, False, "none", BOX)
    assert plan.upload == ["p.jpg"] and plan.delete == ["MY_F1"]


def test_changed_portrait_fill_without_size_uploads_again():
    plan = plan_sync(
        {"a.jpg": [1.0, 10]}, {"a.jpg": _rec("MY_F1")}, {"MY_F1"}, False, "blur"
    )
    assert plan.upload == ["a.jpg"] and plan.delete == ["MY_F1"]


def test_same_portrait_fill_does_nothing():
    record = {**_rec("MY_F1"), "portrait_fill": "blur"}
    plan = plan_sync({"a.jpg": [1.0, 10]}, {"a.jpg": record}, {"MY_F1"}, False, "blur")
    assert plan.upload == [] and plan.delete == []


def test_undated_art_keeps_its_date_by_default():
    # A re-send gives a new content id: never without being asked.
    plan = plan_sync(
        {"a.jpg": [1.0, 10]},
        {"a.jpg": _rec("MY_F1")},
        {"MY_F1"},
        False,
        tv_dates={"MY_F1": "2026:12:09 19:27:05"},
        dates={"a.jpg": "2025:12:01 19:17:16"},
    )
    assert plan.upload == [] and plan.delete == []


def test_undated_art_showing_another_date_is_resent_when_asked():
    plan = plan_sync(
        {"a.jpg": [1.0, 10]},
        {"a.jpg": _rec("MY_F1")},
        {"MY_F1"},
        False,
        tv_dates={"MY_F1": "2026:12:09 19:27:05"},
        dates={"a.jpg": "2025:12:01 19:17:16"},
        redate=True,
    )
    assert plan.upload == ["a.jpg"] and plan.delete == ["MY_F1"]


def test_undated_art_showing_its_date_is_left_alone():
    plan = plan_sync(
        {"a.jpg": [1.0, 10]},
        {"a.jpg": _rec("MY_F1")},
        {"MY_F1"},
        False,
        tv_dates={"MY_F1": "2025:12:01 19:17:16"},
        dates={"a.jpg": "2025:12:01 19:17:16"},
        redate=True,
    )
    assert plan.upload == [] and plan.delete == []


def test_art_sent_with_a_date_is_never_resent_for_it():
    # A TV that shows another date than it was sent must not cause an upload
    # every pass.
    record = {**_rec("MY_F1"), "date": "2025:12:01 19:17:16"}
    plan = plan_sync(
        {"a.jpg": [1.0, 10]},
        {"a.jpg": record},
        {"MY_F1"},
        False,
        tv_dates={"MY_F1": "2026:12:09 19:27:05"},
        dates={"a.jpg": "2025:12:01 19:17:16"},
        redate=True,
    )
    assert plan.upload == []


def test_other_art_is_kept_by_default():
    plan = plan_sync(
        {"a.jpg": [1.0, 10]}, {"a.jpg": _rec("MY_F1")}, {"MY_F1", "MY_F9"}, False
    )
    assert plan.delete == []


def test_delete_all_removes_art_not_from_the_folder():
    plan = plan_sync(
        {"a.jpg": [1.0, 10]},
        {"a.jpg": _rec("MY_F1"), "gone.jpg": _rec("MY_F2")},
        {"MY_F1", "MY_F2", "MY_F9"},
        True,
    )
    assert sorted(plan.delete) == ["MY_F2", "MY_F9"]


# --- scan_folder -------------------------------------------------------------


def test_scan_lists_images_only(tmp_path):
    for name in ("a.jpg", "B.JPEG", "c.png", "notes.txt", ".hidden.jpg"):
        (tmp_path / name).write_bytes(b"x")
    (tmp_path / "sub.jpg").mkdir()
    assert sorted(scan_folder(str(tmp_path))) == ["B.JPEG", "a.jpg", "c.png"]


def test_unreadable_folder_is_none_not_empty(tmp_path):
    assert scan_folder(str(tmp_path / "missing")) is None


# --- one sync pass against a fake TV -------------------------------------------


class FakeArtApi:
    def __init__(self, on_tv=(), answer=True):
        self.on_tv = set(on_tv)
        self.dates = {}
        self.answer = answer
        self.next_id = 100
        self.uploaded = []
        self.deleted = []

    async def available(self, category=None, *, strict=False):
        if not self.answer:
            return None
        return [
            {
                "content_id": c,
                "category_id": "MY-C0002",
                "image_date": self.dates.get(c, ""),
            }
            for c in self.on_tv
        ]

    async def upload(self, path, **kwargs):
        self.kwargs = kwargs
        self.next_id += 1
        content_id = f"MY_F{self.next_id}"
        self.on_tv.add(content_id)
        self.dates[content_id] = kwargs.get("date") or "2026:12:15 12:00:00"
        self.uploaded.append(path)
        return content_id

    async def delete(self, content_id):
        self.on_tv.discard(content_id)
        self.deleted.append(content_id)
        return True


def _device(api, calls=None):
    async def _rotation():
        if calls is not None:
            calls.append(1)
        return "landscape"

    async def _thumb(_content_id):
        return None

    return SimpleNamespace(
        _art_api=api,
        _art_mode_is_on=lambda: True,
        _art_panel_size=lambda: (3840, 2160),
        _async_art_rotation=_rotation,
        _retry_new_thumbnail=_thumb,
    )


def _sync(hass, api, folder, delete="synced", portrait_fill="none"):
    return ArtFolderSync(
        hass,
        _device(api),
        "entry1",
        folder=str(folder),
        matte="none",
        portrait_fill=portrait_fill,
        delete_mode=delete,
        slideshow="keep",
        shuffle=True,
        interval=5,
    )


@pytest.fixture(autouse=True)
def _no_throttle(monkeypatch):
    monkeypatch.setattr(
        "custom_components.samsungtv_smart.art_folder_sync.UPLOAD_THROTTLE", 0
    )


async def test_pass_uploads_then_mirrors_a_removal(hass, tmp_path):
    (tmp_path / "a.jpg").write_bytes(b"a")
    (tmp_path / "b.jpg").write_bytes(b"b")
    api = FakeArtApi(on_tv={"MY_F0001"})
    sync = _sync(hass, api, tmp_path)

    first = await sync.async_sync()
    assert len(first["uploaded"]) == 2 and first["deleted"] == []

    second = await sync.async_sync()
    assert second["uploaded"] == [] and second["deleted"] == []

    (tmp_path / "a.jpg").unlink()
    third = await sync.async_sync()
    assert len(third["deleted"]) == 1
    assert "MY_F0001" in api.on_tv  # not ours: kept in the default mode


def _image(path, size):
    Image.new("RGB", size, (200, 40, 40)).save(path, format="JPEG")


async def test_pass_records_the_fill_applied(hass, tmp_path):
    _image(tmp_path / "p.jpg", (300, 400))
    _image(tmp_path / "l.jpg", (400, 300))
    api = FakeArtApi()
    sync = _sync(hass, api, tmp_path, portrait_fill="blur")
    await sync.async_sync()
    assert api.kwargs["portrait_fill"] == "blur"
    assert sync._synced["p.jpg"]["portrait_fill"] == "blur"
    assert sync._synced["p.jpg"]["pixels"] == [300, 400]
    assert sync._synced["l.jpg"]["portrait_fill"] == "none"


async def test_switching_fill_on_only_resends_portraits(hass, tmp_path):
    _image(tmp_path / "p.jpg", (300, 400))
    _image(tmp_path / "l.jpg", (400, 300))
    api = FakeArtApi()
    first = _sync(hass, api, tmp_path)
    await first.async_sync()
    assert len(api.uploaded) == 2
    sync = _sync(hass, api, tmp_path, portrait_fill="blur")
    # Records from before the size was kept: it is read from the header.
    sync._synced = {
        name: {k: v for k, v in record.items() if k not in ("pixels", "portrait_fill")}
        for name, record in first._synced.items()
    }
    result = await sync.async_sync()
    assert len(result["uploaded"]) == 1 and len(result["deleted"]) == 1
    assert api.uploaded[-1].endswith("p.jpg")
    assert sync._synced["l.jpg"]["pixels"] == [400, 300]
    second = await sync.async_sync()
    assert second["uploaded"] == [] and second["deleted"] == []


async def test_rotation_is_not_read_every_pass(hass, tmp_path):
    _image(tmp_path / "p.jpg", (300, 400))
    _image(tmp_path / "l.jpg", (400, 300))
    calls = []
    sync = ArtFolderSync(
        hass,
        _device(FakeArtApi(), calls),
        "entry1",
        folder=str(tmp_path),
        matte="none",
        portrait_fill="blur",
        delete_mode="synced",
        slideshow="keep",
        shuffle=True,
        interval=5,
    )
    await sync.async_sync()  # uploads: reads the rotation once
    first = len(calls)
    # The landscape record stores "none", which differs from "blur": the
    # comparison runs, but on the rotation already known.
    for _ in range(3):
        result = await sync.async_sync()
        assert result["uploaded"] == []
    assert len(calls) == first


async def test_matte_turns_the_fill_off(hass, tmp_path):
    sync = ArtFolderSync(
        hass,
        _device(FakeArtApi()),
        "entry1",
        folder=str(tmp_path),
        matte="shadowbox_polar",
        portrait_fill="blur",
        delete_mode="synced",
        slideshow="keep",
        shuffle=True,
        interval=5,
    )
    assert sync._portrait_fill == "none"


async def test_pass_with_delete_all_clears_other_art(hass, tmp_path):
    (tmp_path / "a.jpg").write_bytes(b"a")
    api = FakeArtApi(on_tv={"MY_F0001"})
    result = await _sync(hass, api, tmp_path, delete="all").async_sync()
    assert result["deleted"] == ["MY_F0001"]
    assert len(api.on_tv) == 1


async def test_tv_without_an_answer_deletes_nothing(hass, tmp_path):
    (tmp_path / "a.jpg").write_bytes(b"a")
    api = FakeArtApi(on_tv={"MY_F0001"}, answer=False)
    result = await _sync(hass, api, tmp_path, delete="all").async_sync()
    assert "error" in result
    assert api.deleted == [] and api.uploaded == []


async def test_missing_folder_deletes_nothing(hass, tmp_path):
    (tmp_path / "a.jpg").write_bytes(b"a")
    api = FakeArtApi()
    sync = _sync(hass, api, tmp_path)
    await sync.async_sync()
    for item in tmp_path.iterdir():
        item.unlink()
    tmp_path.rmdir()  # e.g. the share is unmounted
    result = await sync.async_sync()
    assert "error" in result
    assert api.deleted == []


@pytest.mark.parametrize("delete", ["synced", "all"])
async def test_empty_folder_deletes_nothing(hass, tmp_path, tmp_path_factory, delete):
    # A share that is down usually leaves its mount point behind, empty:
    # listdir works, so the folder is "readable" but must not read as
    # "every file was removed" — least of all with delete mode "all", which
    # would also remove photos sent from the phone.
    (tmp_path / "a.jpg").write_bytes(b"a")
    (tmp_path / "b.jpg").write_bytes(b"b")
    api = FakeArtApi(on_tv={"MY_F0001"})  # a photo sent from the phone
    sync = _sync(hass, api, tmp_path, delete=delete)
    await sync.async_sync()
    on_tv = set(api.on_tv)
    deleted = list(api.deleted)
    share = tmp_path_factory.mktemp("share")
    for item in list(tmp_path.iterdir()):
        shutil.move(item, share / item.name)  # the mount point stays, empty
    result = await sync.async_sync()
    assert "error" in result
    assert api.deleted == deleted
    assert api.on_tv == on_tv
    # The share comes back unchanged: nothing to upload or delete again.
    for item in list(share.iterdir()):
        shutil.move(item, tmp_path / item.name)
    back = await sync.async_sync()
    assert back["uploaded"] == [] and back["deleted"] == []


async def test_empty_folder_from_the_start_deletes_nothing(hass, tmp_path):
    api = FakeArtApi(on_tv={"MY_F0001"})
    result = await _sync(hass, api, tmp_path, delete="all").async_sync()
    assert "error" in result
    assert api.deleted == [] and api.on_tv == {"MY_F0001"}


# --- photo dates ---------------------------------------------------------------


def _photo(path, taken=None):
    exif = Image.Exif()
    if taken:
        exif.get_ifd(0x8769)[36867] = taken  # DateTimeOriginal
    Image.new("RGB", (400, 300), (40, 120, 200)).save(
        path, format="JPEG", exif=exif.tobytes()
    )


def test_photo_date_reads_when_the_photo_was_taken(tmp_path):
    _photo(tmp_path / "a.jpg", "2025:12:01 19:17:16")
    assert photo_date(str(tmp_path / "a.jpg")) == "2025:12:01 19:17:16"


def test_photo_date_without_exif_is_none(tmp_path):
    _photo(tmp_path / "a.jpg")
    (tmp_path / "b.jpg").write_bytes(b"not an image")
    assert photo_date(str(tmp_path / "a.jpg")) is None
    assert photo_date(str(tmp_path / "b.jpg")) is None


def test_file_date_falls_back_to_the_modification_time(tmp_path):
    _photo(tmp_path / "a.jpg")
    os.utime(tmp_path / "a.jpg", (0, 1_700_000_000))
    expected = datetime.fromtimestamp(1_700_000_000).strftime("%Y:%m:%d %H:%M:%S")
    assert file_date(str(tmp_path / "a.jpg"), 1_700_000_000) == expected


async def test_pass_sends_and_records_the_photo_date(hass, tmp_path):
    _photo(tmp_path / "a.jpg", "2025:12:01 19:17:16")
    api = FakeArtApi()
    sync = _sync(hass, api, tmp_path)
    await sync.async_sync()
    assert api.kwargs["date"] == "2025:12:01 19:17:16"
    assert sync._synced["a.jpg"]["date"] == "2025:12:01 19:17:16"


async def test_pass_resends_undated_art_only_when_asked(hass, tmp_path):
    _photo(tmp_path / "a.jpg", "2025:12:01 19:17:16")
    _photo(tmp_path / "b.jpg", "2025:12:02 08:00:00")
    api = FakeArtApi()
    sync = _sync(hass, api, tmp_path)
    await sync.async_sync()
    # As art synced before dates were: no date recorded, and the TV shows the
    # sync time for a.jpg but already the right date for b.jpg.
    for record in sync._synced.values():
        record.pop("date")
    api.dates[sync._synced["a.jpg"]["content_id"]] = "2026:12:09 19:27:05"

    plain = await sync.async_sync()
    assert plain["uploaded"] == [] and plain["deleted"] == []
    assert "date" not in sync._synced["a.jpg"]  # keeps the TV's date
    assert sync._synced["b.jpg"]["date"] == "2025:12:02 08:00:00"

    again = await sync.async_sync(redate=True)
    assert api.uploaded[-1].endswith("a.jpg") and len(again["uploaded"]) == 1
    assert sync._synced["a.jpg"]["date"] == "2025:12:01 19:17:16"

    third = await sync.async_sync(redate=True)
    assert third["uploaded"] == [] and third["deleted"] == []
