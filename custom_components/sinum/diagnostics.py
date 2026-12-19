"""Diagnostics: a redacted dump that helps support new device types."""
from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_TOKEN
from homeassistant.core import HomeAssistant

from .coordinator import SinumConfigEntry

TO_REDACT = {
    CONF_TOKEN, "token", "password", "login", "pin", "pin_code", "mac", "address", "uid",
    "tdfp_uuid", "uuid", "ip", "url", "url2", "url3", "latitude", "longitude", "serial",
}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: SinumConfigEntry) -> dict[str, Any]:
    coordinator = entry.runtime_data
    data = coordinator.data
    return async_redact_data(
        {
            "entry": {"data": dict(entry.data), "options": dict(entry.options)},
            "catalog_api_version": coordinator.catalog.api_version,
            "info": data.info,
            "websocket_connected": coordinator.ws_connected,
            "websocket_auth_mode": coordinator.ws_auth_mode,
            "websocket_auth_rejected": coordinator.ws_auth_rejected,
            "websocket_samples": list(coordinator.ws_samples),
            "unknown_types": sorted(
                {f"{d.device_class}/{d.type}/{d.variant}" for d in data.devices.values()
                 if not coordinator.catalog.is_known(d.device_class, d.type)}
            ),
            "devices": [d.data for d in data.devices.values()],
            "parents": list(data.parents.values()),
            "rooms": list(data.rooms.values()),
            "scenes": [{k: v for k, v in s.items() if k not in ("lua", "schema")} for s in data.scenes.values()],
        },
        TO_REDACT,
    )
