"""Folder sync: keep a folder of images mirrored to the Frame's My Photos.

Opt-in (Options -> Folder sync). Every few minutes, while the TV is in Art
Mode, the folder is compared with what this feature uploaded before:

- new or changed files are uploaded (same normalisation as every other upload
  path: sRGB, panel-fitted baseline JPEG);
- art whose file left the folder is deleted from the TV;
- art someone deleted on the TV is uploaded again;
- with "delete all", any other My Photos art is deleted too, so the TV shows
  exactly the folder; by default only art this feature uploaded is touched.

What was uploaded is recorded in Home Assistant's own storage, not in the
folder, so a read-only folder (a NAS share, a media mount) works. The folder is
polled rather than watched: inotify does not see changes made over NFS/SMB.

Optionally the TV's own slideshow is kept on for My Photos. The TV rotates the
images by itself; this only re-applies the setting when it has been turned off
or changed, and brings the TV back to My Photos when it falls back to a
built-in artwork (which it does when the image on screen is deleted).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import logging
import os
import random
import stat
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store

from .api._image_prep import (
    PORTRAIT_FILL_NONE,
    fill_for,
    fit_box,
    oriented_size,
    photo_date,
)
from .api._upload_sidecar import IMAGE_EXTS

if TYPE_CHECKING:
    from .media_player import SamsungTVDevice

_LOGGER = logging.getLogger(__name__)

PERSONAL_CATEGORY = "MY-C0002"
STORAGE_VERSION = 1
# Seconds between uploads: large batches fail partway through without spacing.
UPLOAD_THROTTLE = 3.0

SLIDESHOW_KEEP = "keep"
DELETE_SYNCED = "synced"
DELETE_ALL = "all"


def scan_folder(folder: str) -> dict[str, list[float | int]] | None:
    """Return ``{filename: [mtime, size]}`` for the images directly in ``folder``.

    ``None`` when the folder cannot be read. That must never be mistaken for an
    empty folder, or an unmounted share would delete every synced image. An
    empty result is no safer (an unmounted share often leaves an empty mount
    point), and ``ArtFolderSync`` stops the pass on it too. Blocking: call from
    the executor.
    """
    try:
        names = os.listdir(folder)
    except OSError:
        return None
    files: dict[str, list[float | int]] = {}
    for name in names:
        if name.startswith(".") or not name.lower().endswith(IMAGE_EXTS):
            continue
        try:
            info = os.stat(os.path.join(folder, name))
        except OSError:
            continue
        if stat.S_ISREG(info.st_mode):
            files[name] = [info.st_mtime, info.st_size]
    return files


def read_pixels(folder: str, names: list[str]) -> dict[str, list[int]]:
    """``{filename: [width, height]}`` as displayed, from the image headers.

    Files that cannot be read are left out. Blocking: call from the executor.
    """
    pixels: dict[str, list[int]] = {}
    for name in names:
        size = oriented_size(os.path.join(folder, name))
        if size is not None:
            pixels[name] = list(size)
    return pixels


def file_date(path: str, mtime: float) -> str:
    """The date the Frame should show for the image at ``path``.

    When the photo was taken (EXIF), else the file's modification time, in the
    TV's "YYYY:MM:DD HH:MM:SS" form. Without it the TV stamps the upload time,
    so every synced photo would carry the day it was synced. Blocking: call
    from the executor.
    """
    return photo_date(path) or datetime.fromtimestamp(mtime).strftime(
        "%Y:%m:%d %H:%M:%S"
    )


def read_dates(
    folder: str, files: dict[str, list[float | int]], names: list[str]
) -> dict[str, str]:
    """``{filename: date}`` (``file_date``) for ``names``. Blocking."""
    return {
        name: file_date(os.path.join(folder, name), files[name][0])
        for name in names
        if name in files
    }


def _file_changed(record: dict[str, Any], now: list[float | int]) -> bool:
    """True when the file's mtime or size differs from the record's."""
    return [record.get("mtime"), record.get("size")] != list(now)


def _fill_changed(
    record: dict[str, Any], portrait_fill: str, box: tuple[int, int] | None
) -> bool:
    """True when ``record``'s art would come out different with ``portrait_fill``.

    The record holds the fill that was applied ("none" for an image that did
    not need one, and for a record from before the option) and the image's
    pixel size. With both, only an image whose fill actually changes counts:
    a landscape photo stays "none" whatever the setting. Without the size the
    change is assumed to apply.
    """
    applied = record.get("portrait_fill", PORTRAIT_FILL_NONE)
    if applied == portrait_fill:
        return False
    pixels = record.get("pixels")
    if box is None or not pixels:
        return True
    return fill_for(tuple(pixels), box, portrait_fill) != applied


def _date_changed(
    record: dict[str, Any],
    name: str,
    content_id: str | None,
    tv_dates: dict[str, str] | None,
    dates: dict[str, str] | None,
) -> bool:
    """True when art sent without a date shows another date than its file's.

    Only a record without "date" counts: art sent with one is never sent again
    for its date, even if the TV were to show another, so a TV that ignores
    the date cannot cause an upload every pass.
    """
    if "date" in record or not tv_dates or not dates:
        return False
    shown, wanted = tv_dates.get(content_id or ""), dates.get(name)
    return bool(shown and wanted and shown != wanted)


@dataclass
class SyncPlan:
    """What one sync pass will do."""

    upload: list[str] = field(default_factory=list)  # filenames
    delete: list[str] = field(default_factory=list)  # content ids
    forget: list[str] = field(default_factory=list)  # filenames to unrecord


def plan_sync(
    files: dict[str, list[float | int]],
    synced: dict[str, dict[str, Any]],
    on_tv: set[str],
    delete_all: bool,
    portrait_fill: str = PORTRAIT_FILL_NONE,
    box: tuple[int, int] | None = None,
    tv_dates: dict[str, str] | None = None,
    dates: dict[str, str] | None = None,
    redate: bool = False,
) -> SyncPlan:
    """Work out uploads and deletes. Pure, so it can be tested without a TV.

    ``files``: the folder now (``scan_folder``). ``synced``: what this feature
    uploaded before, ``{filename: {content_id, mtime, size}}``. ``on_tv``: the
    content ids currently in My Photos. ``portrait_fill``: the current
    setting, and ``box`` the panel box it is applied to (``fit_box``); art
    whose fill would change with them is uploaded again (see
    ``_fill_changed``). ``tv_dates``: the date the TV shows for each content
    id, and ``dates`` the date of each file whose record has none (art sent
    before dates were). With ``redate`` (asked for in the service), such art
    is uploaded again once when they differ, so it shows when the photo was
    taken rather than when it was synced. Never by default: a re-send gives
    the art a new content id, which breaks selections, favourites and
    automations that refer to the old one.
    """
    plan = SyncPlan()
    for name, record in synced.items():
        content_id = record.get("content_id")
        if name not in files:
            plan.forget.append(name)
            if content_id in on_tv:
                plan.delete.append(content_id)
        elif content_id not in on_tv:
            # Deleted on the TV (or the upload never landed): put it back.
            plan.forget.append(name)
            plan.upload.append(name)
        elif (
            _file_changed(record, files[name])
            or _fill_changed(record, portrait_fill, box)
            or (redate and _date_changed(record, name, content_id, tv_dates, dates))
        ):
            # Changed (or uploaded with another portrait fill): upload the new
            # version, then delete the old one.
            plan.forget.append(name)
            plan.upload.append(name)
            plan.delete.append(content_id)
    plan.upload.extend(name for name in files if name not in synced)
    if delete_all:
        kept = {
            record.get("content_id")
            for name, record in synced.items()
            if name not in plan.forget
        }
        plan.delete.extend(
            content_id
            for content_id in sorted(on_tv)
            if content_id not in kept and content_id not in plan.delete
        )
    plan.upload.sort()
    return plan


class ArtFolderSync:
    """Periodic folder -> My Photos sync for one Frame TV."""

    def __init__(
        self,
        hass: HomeAssistant,
        device: SamsungTVDevice,
        entry_id: str,
        *,
        folder: str,
        matte: str,
        portrait_fill: str = "none",
        delete_mode: str,
        slideshow: str,
        shuffle: bool,
        interval: int,
    ) -> None:
        """Set up (not started) for ``device``."""
        self._hass = hass
        self._device = device
        self._folder = folder
        self._matte = matte or "none"
        # With a matte the TV no longer fills the screen, and a filled image
        # would only show the photo smaller inside the matte: no fill then.
        self._portrait_fill = (
            portrait_fill or PORTRAIT_FILL_NONE
            if self._matte == "none"
            else PORTRAIT_FILL_NONE
        )
        self._delete_all = delete_mode == DELETE_ALL
        self._slideshow = slideshow or SLIDESHOW_KEEP
        self._shuffle = shuffle
        self._interval = timedelta(minutes=max(1, int(interval)))
        self._store: Store = Store(
            hass, STORAGE_VERSION, f"samsungtv_smart_art_folder_sync_{entry_id}"
        )
        self._synced: dict[str, dict[str, Any]] | None = None
        self._rotation: str | None = None
        self._lock = asyncio.Lock()
        self._unsub = None
        self._task: asyncio.Task | None = None
        self.last_result: dict[str, Any] | None = None

    @property
    def settings(self) -> tuple:
        """The settings this instance runs with (to detect option changes)."""
        return (
            self._folder,
            self._matte,
            self._portrait_fill,
            self._delete_all,
            self._slideshow,
            self._shuffle,
            self._interval,
        )

    @callback
    def async_start(self) -> None:
        """Start polling, with a first pass right away."""
        self._unsub = async_track_time_interval(
            self._hass, self._async_tick, self._interval
        )
        self._task = self._hass.async_create_task(self._async_tick())

    @callback
    def async_stop(self) -> None:
        """Stop polling and cancel a running pass."""
        if self._unsub is not None:
            self._unsub()
            self._unsub = None
        if self._task is not None and not self._task.done():
            self._task.cancel()
        self._task = None

    async def _async_tick(self, _now=None) -> None:
        """Scheduled pass: only in Art Mode, never overlapping."""
        if self._lock.locked() or self._device._art_mode_is_on() is not True:
            return
        try:
            await self.async_sync()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - keep the timer alive
            _LOGGER.exception("Frame Art: folder sync of %s failed", self._folder)

    async def async_sync(self, redate: bool = False) -> dict[str, Any]:
        """Run one sync pass now and return what it did.

        ``redate``: also re-send art synced before photo dates were sent, so
        it shows its photo's date (see ``plan_sync``).
        """
        async with self._lock:
            result = await self._async_sync(redate)
        self.last_result = result
        return result

    async def _async_rotation(self) -> str | None:
        """The panel's rotation; the last one read when the TV does not answer.

        A missed read must not make a portrait-hung Frame look landscape, or
        the fill comparison would re-send art for nothing.
        """
        rotation = await self._device._async_art_rotation()
        if rotation is not None:
            self._rotation = rotation
        return self._rotation

    async def _async_load(self) -> dict[str, dict[str, Any]]:
        if self._synced is None:
            data = await self._store.async_load() or {}
            self._synced = dict(data.get("files", {}))
        return self._synced

    async def _async_save(self) -> None:
        await self._store.async_save({"folder": self._folder, "files": self._synced})

    async def _async_sync(self, redate: bool = False) -> dict[str, Any]:
        hass, device = self._hass, self._device
        art_api = device._art_api
        files = await hass.async_add_executor_job(scan_folder, self._folder)
        if files is None:
            _LOGGER.warning("Frame Art: folder sync — cannot read %s", self._folder)
            return {"error": f"Folder not found or unreadable: {self._folder}"}
        if not files:
            # A share that is down usually leaves its mount point behind,
            # empty and readable: never take "no images" for "every image was
            # removed". With delete mode "all" that would also delete photos
            # sent from the phone, which may exist nowhere else. To empty the
            # TV, turn folder sync off and delete by hand.
            _LOGGER.warning(
                "Frame Art: folder sync — %s has no images, nothing done "
                "(share not mounted?)",
                self._folder,
            )
            return {"error": f"No images in {self._folder} (share not mounted?)"}

        artwork = await art_api.available(PERSONAL_CATEGORY, strict=True)
        if artwork is None:
            # Never act on a missing answer: it would look like an empty TV.
            return {"error": "The TV did not return its artwork list"}
        tv_dates = {
            item["content_id"]: str(item.get("image_date") or "")
            for item in artwork
            if isinstance(item, dict)
            and item.get("content_id")
            and item.get("category_id", PERSONAL_CATEGORY) == PERSONAL_CATEGORY
        }
        on_tv = set(tv_dates)

        synced = await self._async_load()
        box: tuple[int, int] | None = None
        dirty = False
        fill = self._portrait_fill
        differs = [
            name
            for name, record in synced.items()
            if name in files and record.get("portrait_fill", PORTRAIT_FILL_NONE) != fill
        ]
        if differs:
            # Art sent with another fill than the setting (a landscape photo
            # is "none" whatever it is): find out which of it the setting
            # changes. A record from before the image size was kept gets it
            # once, from the header.
            # The rotation last read is enough here: asking the TV every pass
            # would cost a request whenever a landscape photo sits in the
            # folder with a fill set. Uploads read it afresh anyway.
            rotation = self._rotation or await self._async_rotation()
            panel = device._art_panel_size()
            box = fit_box(panel, panel, rotation)
            missing = [name for name in differs if "pixels" not in synced[name]]
            if missing:
                pixels = await hass.async_add_executor_job(
                    read_pixels, self._folder, missing
                )
                for name, size in pixels.items():
                    synced[name]["pixels"] = size
                dirty = bool(pixels)
        # Art sent before dates were: read each file's date once. Art the TV
        # already shows with that date just gets it recorded; the rest keeps
        # the date it has unless the service asks to re-send it (``redate``).
        # Read once per record: a record that keeps another date is read again
        # only when asked.
        undated = [
            name
            for name, record in synced.items()
            if name in files
            and "date" not in record
            and (redate or "date_checked" not in record)
        ]
        dates: dict[str, str] = {}
        if undated:
            dates = await hass.async_add_executor_job(
                read_dates, self._folder, files, undated
            )
            for name, date in dates.items():
                if tv_dates.get(synced[name].get("content_id", "")) == date:
                    synced[name]["date"] = date
                else:
                    synced[name]["date_checked"] = True
                dirty = True
        plan = plan_sync(
            files,
            synced,
            on_tv,
            self._delete_all,
            fill,
            box,
            tv_dates,
            dates,
            redate,
        )
        for name in plan.forget:
            synced.pop(name, None)

        uploaded: list[str] = []
        failed: list[str] = []
        if plan.upload:
            panel = device._art_panel_size()
            rotation = await self._async_rotation()
            box = fit_box(panel, panel, rotation)
            for index, name in enumerate(plan.upload):
                if index:
                    await asyncio.sleep(UPLOAD_THROTTLE)
                path = os.path.join(self._folder, name)
                mtime, size = files[name]
                date = await hass.async_add_executor_job(file_date, path, mtime)
                content_id = await art_api.upload(
                    path,
                    matte=self._matte,
                    hass=hass,
                    panel=panel,
                    rotation=rotation,
                    portrait_fill=self._portrait_fill,
                    date=date,
                )
                if content_id:
                    record: dict[str, Any] = {
                        "content_id": content_id,
                        "mtime": mtime,
                        "size": size,
                        "portrait_fill": self._portrait_fill,
                        "date": date,
                    }
                    shown = await hass.async_add_executor_job(oriented_size, path)
                    if shown is not None:
                        # Record the fill actually applied, so a later change
                        # of the setting only re-sends the images it alters.
                        record["pixels"] = list(shown)
                        record["portrait_fill"] = fill_for(
                            shown, box, self._portrait_fill
                        )
                    synced[name] = record
                    uploaded.append(content_id)
                    hass.async_create_task(device._retry_new_thumbnail(content_id))
                else:
                    failed.append(name)
            dirty = True
        if dirty:
            await self._async_save()

        deleted: list[str] = []
        for content_id in plan.delete:
            if await art_api.delete(content_id):
                deleted.append(content_id)
        if plan.forget or deleted:
            await self._async_save()

        result: dict[str, Any] = {
            "folder": self._folder,
            "files": len(files),
            "uploaded": uploaded,
            "deleted": deleted,
            "failed": failed,
        }
        if self._slideshow != SLIDESHOW_KEEP and synced:
            result["slideshow"] = await self._async_keep_slideshow(set(synced))
        if uploaded or deleted or failed:
            _LOGGER.info(
                "Frame Art: folder sync of %s — %d uploaded, %d deleted, %d failed",
                self._folder,
                len(uploaded),
                len(deleted),
                len(failed),
            )
        return result

    async def _async_keep_slideshow(self, _names: set[str]) -> str:
        """Keep the TV's own slideshow on My Photos; show My Photos if it left."""
        from .media_player import _parse_slideshow_duration  # noqa: PLC0415

        device = self._device
        if device._art_mode_is_on() is not True:
            return "art_mode_off"

        current = await device._art_api.get_current()
        if (
            isinstance(current, dict)
            and current.get("category_id")
            and current.get("category_id") != PERSONAL_CATEGORY
        ):
            ids = [r["content_id"] for r in (self._synced or {}).values()]
            if ids:
                await device._art_api.select_image(
                    random.choice(ids), category=PERSONAL_CATEGORY
                )

        want = _parse_slideshow_duration(self._slideshow)
        status = await device._get_slideshow_via_active_api()
        if isinstance(status, dict):
            value = str(status.get("value", ""))
            shuffled = status.get("type") == "shuffleslideshow"
            if (
                value == str(want)
                and status.get("category_id") == PERSONAL_CATEGORY
                and shuffled == self._shuffle
            ):
                return "unchanged"
        reply = await device.async_art_set_slideshow(
            self._slideshow, shuffle=self._shuffle, category_id=2, wake=False
        )
        return "error" if reply.get("error") else "set"
