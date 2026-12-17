"""Writable enum device settings."""
from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_CREATE_CONFIG_ENTITIES, DEFAULT_CREATE_CONFIG_ENTITIES
from .coordinator import SinumConfigEntry, SinumCoordinator
from .entity import SinumEntity, entities_for
from .mapping import EntityPlan


async def async_setup_entry(
    hass: HomeAssistant, entry: SinumConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    if not entry.options.get(CONF_CREATE_CONFIG_ENTITIES, DEFAULT_CREATE_CONFIG_ENTITIES):
        return
    async_add_entities(entities_for(entry.runtime_data, "select", SinumSelect))


class SinumSelect(SinumEntity, SelectEntity):
    """A writable enum property, changed with PATCH."""

    def __init__(self, coordinator: SinumCoordinator, device_key: str, plan: EntityPlan) -> None:
        super().__init__(coordinator, device_key, plan)
        self._attr_options = list(plan.meta.options or [])

    @property
    def current_option(self) -> str | None:
        value = self.device.raw(self._plan.key)
        return value if value in self._attr_options else None

    async def async_select_option(self, option: str) -> None:
        await self._patch({self._plan.key: option})
