"""Writable numeric device settings."""
from __future__ import annotations

from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_CREATE_CONFIG_ENTITIES, DEFAULT_CREATE_CONFIG_ENTITIES
from .coordinator import SinumConfigEntry, SinumCoordinator
from .entity import SinumEntity, entities_for
from .mapping import EntityPlan

HA_UNIT = {"ds": "s"}


async def async_setup_entry(
    hass: HomeAssistant, entry: SinumConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    if not entry.options.get(CONF_CREATE_CONFIG_ENTITIES, DEFAULT_CREATE_CONFIG_ENTITIES):
        return
    async_add_entities(entities_for(entry.runtime_data, "number", SinumNumber))


class SinumNumber(SinumEntity, NumberEntity):
    """A writable numeric property, changed with PATCH."""

    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator: SinumCoordinator, device_key: str, plan: EntityPlan) -> None:
        super().__init__(coordinator, device_key, plan)
        meta = plan.meta
        scale = meta.scale or 1.0
        if meta.unit == "temperature":
            self._attr_native_unit_of_measurement = self.temperature_unit
            self._attr_device_class = NumberDeviceClass.TEMPERATURE
        elif meta.unit:
            self._attr_native_unit_of_measurement = HA_UNIT.get(meta.unit, meta.unit)
        if meta.minimum is not None:
            self._attr_native_min_value = meta.minimum * scale
        else:
            self._attr_native_min_value = -1_000_000
        if meta.maximum is not None:
            self._attr_native_max_value = meta.maximum * scale
        else:
            self._attr_native_max_value = 1_000_000
        step = (meta.step or 1) * scale
        self._attr_native_step = step if meta.kind == "integer" or scale != 1 else 0.001

    @property
    def native_value(self) -> float | None:
        value = self.device.value(self._plan.key)
        return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None

    async def async_set_native_value(self, value: float) -> None:
        await self._patch({self._plan.key: self._plan.meta.to_raw(value)})
