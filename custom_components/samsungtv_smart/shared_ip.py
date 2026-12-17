"""Shared IP status and fallback deadlines."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import math
import time
from typing import Any

from .const import (
    CONF_ENABLE_IP_CONTROL,
    CONF_IP_CONTROL_TOKEN,
    DATA_IP_CONTROL_STATE_COORDINATOR,
    DOMAIN,
)

# Seconds after a picture mode switch, or after a write, before a per-mode
# picture value is read again. The TV keeps the backlight per picture mode,
# and separately for SDR and HDR. Measured on a 2023 S90C (QE65S90C,
# 23_PTM_QD_T09): a backlightControl read right after a write, and during the
# 2 to 3 s HDMI re-sync that follows a switch, can answer with the other
# variant's value; the answers settled within about 5 s.
PICTURE_MODE_SETTLE = 6.0


def state_coordinator(hass: Any, entry_id: str) -> Any | None:
    """Return shared status only while IP Control is enabled and paired."""
    entries = getattr(hass, "config_entries", None)
    if entries is None:
        return None
    entry = entries.async_get_entry(entry_id)
    if (
        entry is None
        or not entry.data.get(CONF_IP_CONTROL_TOKEN)
        or not entry.options.get(CONF_ENABLE_IP_CONTROL, True)
    ):
        return None
    return (
        hass.data.get(DOMAIN, {})
        .get(entry_id, {})
        .get(DATA_IP_CONTROL_STATE_COORDINATOR)
    )


def shared_field(coordinator: Any, field: str) -> tuple[Any, float] | None:
    """Return the field and its monotonic request time, or None if unavailable."""
    if not getattr(coordinator, "last_update_success", False):
        return None
    data = getattr(coordinator, "data", None)
    if not isinstance(data, dict) or data.get("powered_off"):
        return None
    tv = data.get("tv")
    observed = data.get("polled_at")
    if (
        not isinstance(tv, dict)
        or field not in tv
        or type(observed) not in (int, float)
        or not math.isfinite(observed)
    ):
        return None
    return tv[field], observed


class ReadDeadline:
    """Keep fallback reads within their original interval."""

    def __init__(self, interval: float, refresh: Callable[[], None]) -> None:
        self.interval = interval
        self._refresh = refresh
        self.observed_at: float | None = None
        self._timer: asyncio.TimerHandle | None = None
        self._closed = False

    def accepts(self, observed_at: float) -> bool:
        return (
            not self._closed
            and 0 <= time.monotonic() - observed_at < self.interval
            and (self.observed_at is None or observed_at >= self.observed_at)
        )

    def current(self) -> bool:
        return self.observed_at is not None and self.accepts(self.observed_at)

    def record(self, observed_at: float) -> None:
        if self._closed:
            return
        if self.observed_at is not None and observed_at <= self.observed_at:
            return
        self.observed_at = observed_at
        if self._timer is not None:
            self._timer.cancel()
        self._timer = asyncio.get_running_loop().call_later(
            max(0.0, observed_at + self.interval - time.monotonic()), self._due
        )

    def _due(self) -> None:
        self._timer = None
        if not self._closed:
            self._refresh()

    def close(self) -> None:
        self._closed = True
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None


class PictureModeSettle:
    """Tell the per-mode picture values when to read the TV again.

    The shared state poll already reports the picture mode, HDR suffix
    included. When that changes, the listeners are called once the TV has had
    PICTURE_MODE_SETTLE seconds, and ``settling`` is True until then so that a
    periodic read landing in between is not used. No request is made here:
    the listeners read through their usual path, one call at a time.
    """

    def __init__(self, hass: Any, entry_id: str) -> None:
        self._hass = hass
        self._entry_id = entry_id
        self._coordinator: Any | None = None
        self._unsub: Callable[[], None] | None = None
        self._listeners: list[Callable[[], None]] = []
        self._mode: str | None = None
        self._timer: asyncio.TimerHandle | None = None
        self._reread_due = False
        self._closed = False

    @property
    def settling(self) -> bool:
        """True while a value read from the TV may be a stale one."""
        return self._timer is not None

    def add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Call ``listener`` after each picture mode switch has settled."""
        self._listeners.append(listener)

        def remove() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return remove

    def bind(self) -> None:
        """Follow the shared state poll; safe to call on every update.

        The poll belongs to the sensor platform, which may be set up after the
        platform that owns this object, and is replaced when IP Control is
        paired again.
        """
        if self._closed:
            return
        coordinator = state_coordinator(self._hass, self._entry_id)
        if coordinator is self._coordinator:
            return
        if self._unsub is not None:
            self._unsub()
            self._unsub = None
        self._coordinator = coordinator
        if coordinator is not None:
            self._unsub = coordinator.async_add_listener(self._snapshot_changed)
            self._snapshot_changed()

    def switched(self, mode: str) -> None:
        """A picture mode switch made through this integration, ``mode`` echoed.

        The picture mode select knows the moment and the value the TV echoed,
        so the settle time starts now instead of when the state poll notices
        (up to its 10 s interval later). A switch made with the remote can
        only be seen by that poll, and is left to it.
        """
        if self._closed or not isinstance(mode, str) or not mode:
            return
        self._mode = mode
        self._reread_due = True
        self._start_timer()

    def hold(self) -> None:
        """Start the settle time after a write to a per-mode value."""
        if not self._closed:
            self._start_timer()

    def close(self) -> None:
        self._closed = True
        if self._unsub is not None:
            self._unsub()
            self._unsub = None
        self._coordinator = None
        self._cancel_timer()
        self._listeners.clear()

    def _snapshot_changed(self) -> None:
        reading = shared_field(self._coordinator, "pictureMode")
        if reading is None:
            # Off, or no answer: the mode is not known to have changed.
            return
        mode = reading[0]
        if not isinstance(mode, str) or not mode:
            return
        previous, self._mode = self._mode, mode
        if previous is None or previous == mode:
            return
        self._reread_due = True
        self._start_timer()

    def _start_timer(self) -> None:
        self._cancel_timer()
        self._timer = asyncio.get_running_loop().call_later(
            PICTURE_MODE_SETTLE, self._settled
        )

    def _cancel_timer(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def _settled(self) -> None:
        self._timer = None
        if self._closed or not self._reread_due:
            return
        self._reread_due = False
        for listener in tuple(self._listeners):
            listener()
