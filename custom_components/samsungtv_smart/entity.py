"""Base SamsungTV Entity."""

from __future__ import annotations

import html
from typing import Any

from homeassistant.const import CONF_HOST, CONF_ID, CONF_MAC, CONF_NAME
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import CONF_DEVICE_MODEL, CONF_DEVICE_NAME, CONF_DEVICE_OS, DOMAIN


class SamsungTVEntity(Entity):
    """Defines a base SamsungTV entity."""

    _attr_has_entity_name = True

    def __init__(self, config: dict[str, Any], entry_id: str) -> None:
        """Initialize the class."""
        self._name = config.get(CONF_NAME, config[CONF_HOST])
        self._mac = config.get(CONF_MAC)
        self._attr_unique_id = config.get(CONF_ID, entry_id)

        model = html.unescape(config.get(CONF_DEVICE_MODEL, "Samsung TV"))
        if dev_name := config.get(CONF_DEVICE_NAME):
            model = f"{model} ({html.unescape(dev_name)})"

        # Build every field up front and pass it to the constructor: Home
        # Assistant 2026.12 turned DeviceInfo into a dataclass, and setting
        # fields by key afterwards is deprecated (stops working in 2027.12).
        # Keyword arguments work with both the old TypedDict and the dataclass.
        device_info: dict[str, Any] = {}
        if self.unique_id:
            device_info["identifiers"] = {(DOMAIN, self.unique_id)}
        # CONF_DEVICE_OS is stored verbatim from the TV's REST payload
        # (device.OS), so its type is whatever the firmware sent. The device
        # registry accepts only a string, and passing anything else has been
        # deprecated since Home Assistant 2026.x — it stops working in
        # 2026.12.0. Some payloads carry a list; join it rather than dropping
        # the information, and stringify anything else.
        if dev_os := config.get(CONF_DEVICE_OS):
            if isinstance(dev_os, (list, tuple, set)):
                dev_os = ", ".join(str(part) for part in dev_os)
            elif not isinstance(dev_os, str):
                dev_os = str(dev_os)
            if dev_os:
                device_info["sw_version"] = dev_os
        if self._mac:
            device_info["connections"] = {(CONNECTION_NETWORK_MAC, self._mac)}

        self._attr_device_info = DeviceInfo(
            manufacturer="Samsung Electronics",
            model=model,
            name=self._name,
            **device_info,
        )
