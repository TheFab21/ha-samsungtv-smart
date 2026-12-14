"""A just-selected source is held while the TV switches input.

Home Assistant re-reads the media player right after select_source, and the
cached IP Control input only changes once the TV has switched and been read
back, so the source used to jump back to the previous input for 2 to 5 s.
"""

import time

import pytest

from custom_components.samsungtv_smart import media_player as mp
from custom_components.samsungtv_smart.media_player import SamsungTVDevice


class _Device(SamsungTVDevice):
    state = mp.MediaPlayerState.ON


def _device(reported):
    entity = object.__new__(_Device)
    entity._running_app = mp.DEFAULT_APP
    entity._source = None
    entity._pending_source = None
    entity.reported = reported
    entity._derive_source = lambda: entity.reported
    return entity


def test_selected_source_held_until_the_tv_reports_it(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(mp.time, "monotonic", lambda: clock[0])
    dev = _device("TV")
    dev._pending_source = ("CINEMA 60", clock[0])

    # Immediate re-read and the 1 s read-back still see the old input.
    assert dev._get_source() == "CINEMA 60"
    clock[0] += 1
    assert dev._get_source() == "CINEMA 60"

    # The TV has switched: the hold is released.
    dev.reported = "CINEMA 60"
    assert dev._get_source() == "CINEMA 60"
    assert dev._pending_source is None

    # A later change made on the remote shows normally.
    dev.reported = "TV"
    assert dev._get_source() == "TV"


def test_reported_source_wins_after_the_grace_window(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(mp.time, "monotonic", lambda: clock[0])
    dev = _device("TV")
    dev._pending_source = ("CINEMA 60", clock[0])
    clock[0] += mp.SOURCE_PENDING_GRACE + 1
    assert dev._get_source() == "TV"
    assert dev._pending_source is None


@pytest.mark.parametrize("reported", [None])
def test_no_hold_when_the_tv_reports_nothing(reported):
    # Off or unknown: never invent a source.
    dev = _device(reported)
    dev._pending_source = ("CINEMA 60", time.monotonic())
    assert dev._get_source() is None
    assert dev._pending_source is None


def test_an_app_starting_releases_the_hold():
    dev = _device("Netflix")
    dev._pending_source = ("CINEMA 60", time.monotonic())
    dev._running_app = "Netflix"
    assert dev._get_source() == "Netflix"
    assert dev._pending_source is None


def test_no_pending_means_reported_source():
    assert _device("HDMI 1")._get_source() == "HDMI 1"
