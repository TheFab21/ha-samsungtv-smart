"""What the TV last said about its Art Mode selects, kept across restarts.

Some Frames stop answering art requests a while after Art Mode ends (a 2023
QE32LS03C still answered after 5 minutes, no longer after 14). A restart in that
state used to lose the motion, brightness sensor and matte selects until Art Mode
was turned on, so their options and values are kept on disk.
"""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store

from .const import DOMAIN

_SAVE_DELAY = 5


class ArtSelectCache:
    """Options and last value of each art select, by key."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        """Initialize the cache of one TV."""
        self._store: Store = Store(hass, 1, f"{DOMAIN}_art_selects_{entry_id}")
        self._data: dict[str, Any] = {}

    async def async_load(self) -> None:
        """Read what was kept."""
        data = await self._store.async_load()
        if isinstance(data, dict):
            self._data = data

    async def async_remove(self) -> None:
        """Forget this TV."""
        await self._store.async_remove()

    def get(self, key: str) -> tuple[list[str], str | None] | None:
        """Return the options and value kept for a select, or None."""
        kept = self._data.get(key)
        if not isinstance(kept, dict):
            return None
        options = kept.get("options")
        if not isinstance(options, list) or not options:
            return None
        options = [str(option) for option in options]
        value = kept.get("value")
        return options, value if value in options else None

    @callback
    def remember(self, key: str, options: list[str], value: str | None) -> None:
        """Keep the options and value of a select, if they changed."""
        kept = {"options": list(options), "value": value}
        if self._data.get(key) == kept:
            return
        self._data[key] = kept
        self._store.async_delay_save(lambda: dict(self._data), _SAVE_DELAY)
