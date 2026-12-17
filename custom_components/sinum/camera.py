"""Cameras connected to the Sinum video module (snapshots)."""
from __future__ import annotations

import base64
import logging

from homeassistant.components.camera import Camera
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import SinumError
from .coordinator import SinumConfigEntry, SinumCoordinator
from .entity import SinumEntity, entities_for
from .mapping import EntityPlan

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant, entry: SinumConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities(entities_for(entry.runtime_data, "camera", SinumCamera))


class SinumCamera(SinumEntity, Camera):
    """Snapshot camera. The central unit caches frames for up to 30 s."""

    def __init__(self, coordinator: SinumCoordinator, device_key: str, plan: EntityPlan) -> None:
        SinumEntity.__init__(self, coordinator, device_key, plan)
        Camera.__init__(self)
        self._attr_name = None

    async def async_camera_image(self, width: int | None = None, height: int | None = None) -> bytes | None:
        try:
            snapshot = await self.coordinator.client.get_snapshot(self.device.id)
        except SinumError as err:
            _LOGGER.debug("Snapshot failed for %s: %s", self.device.name, err)
            return None
        payload = snapshot.get("payload") if isinstance(snapshot, dict) else None
        if not payload:
            return None
        if isinstance(payload, str) and payload.startswith("data:"):
            payload = payload.split(",", 1)[1]
        try:
            return base64.b64decode(payload)
        except (ValueError, TypeError):
            return None
