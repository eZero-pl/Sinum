"""Binary sensors for Sinum device properties."""
from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import SinumConfigEntry, SinumCoordinator
from .entity import SinumEntity, entities_for
from .mapping import EntityPlan


async def async_setup_entry(
    hass: HomeAssistant, entry: SinumConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities(entities_for(entry.runtime_data, "binary_sensor", SinumBinarySensor))


class SinumBinarySensor(SinumEntity, BinarySensorEntity):
    """A read-only boolean property."""

    def __init__(self, coordinator: SinumCoordinator, device_key: str, plan: EntityPlan) -> None:
        super().__init__(coordinator, device_key, plan)
        if plan.device_class:
            try:
                self._attr_device_class = BinarySensorDeviceClass(plan.device_class)
            except ValueError:
                self._attr_device_class = None

    @property
    def is_on(self) -> bool | None:
        value = self.device.raw(self._plan.key)
        return value if isinstance(value, bool) else None
