"""Lock: virtual wicket (electric strike)."""
from __future__ import annotations

from typing import Any

from homeassistant.components.lock import LockEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import SinumConfigEntry, SinumCoordinator
from .entity import SinumEntity, entities_for
from .mapping import EntityPlan


async def async_setup_entry(
    hass: HomeAssistant, entry: SinumConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities(entities_for(entry.runtime_data, "lock", SinumWicket))


class SinumWicket(SinumEntity, LockEntity):
    """Wicket states: locked, unlocked, closed, open."""

    def __init__(self, coordinator: SinumCoordinator, device_key: str, plan: EntityPlan) -> None:
        super().__init__(coordinator, device_key, plan)
        self._attr_name = None

    @property
    def is_locked(self) -> bool | None:
        state = self.device.raw("state")
        if state is None:
            return None
        return state in ("locked", "closed")

    @property
    def is_open(self) -> bool:
        return self.device.raw("state") == "open"

    async def async_lock(self, **kwargs: Any) -> None:
        await self._command("lock")

    async def async_unlock(self, **kwargs: Any) -> None:
        await self._command("unlock")
