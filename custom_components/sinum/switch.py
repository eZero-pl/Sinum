"""Switches: relays (primary) and writable boolean settings."""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchDeviceClass, SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_CREATE_CONFIG_ENTITIES, DEFAULT_CREATE_CONFIG_ENTITIES
from .coordinator import SinumConfigEntry, SinumCoordinator
from .entity import SinumEntity, entities_for
from .mapping import EntityPlan

OUTLET_PURPOSES = {"heater", "cooler", "humidifier", "fan", "pump", "heating_device", "cooling_device", "fireplace"}


async def async_setup_entry(
    hass: HomeAssistant, entry: SinumConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    config = entry.options.get(CONF_CREATE_CONFIG_ENTITIES, DEFAULT_CREATE_CONFIG_ENTITIES)

    def factory(coordinator: SinumCoordinator, key: str, plan: EntityPlan):
        if plan.key == "_primary":
            return SinumRelaySwitch(coordinator, key, plan)
        return SinumSettingSwitch(coordinator, key, plan)

    async_add_entities(entities_for(entry.runtime_data, "switch", factory, config_entities=config))


class SinumRelaySwitch(SinumEntity, SwitchEntity):
    """A relay output."""

    def __init__(self, coordinator: SinumCoordinator, device_key: str, plan: EntityPlan) -> None:
        super().__init__(coordinator, device_key, plan)
        purpose = self.device.purpose
        self._attr_device_class = SwitchDeviceClass.OUTLET if purpose in OUTLET_PURPOSES else SwitchDeviceClass.SWITCH
        self._attr_extra_state_attributes = {"purpose": purpose}

    @property
    def is_on(self) -> bool | None:
        state = self.device.raw("state")
        return state if isinstance(state, bool) else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._switch(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._switch(False)

    async def _switch(self, on: bool) -> None:
        command = "turn_on" if on else "turn_off"
        if self.device.has_command(command):
            await self._command(command)
        else:
            await self._patch({"state": on})


class SinumSettingSwitch(SinumEntity, SwitchEntity):
    """A writable boolean property (configuration)."""

    @property
    def is_on(self) -> bool | None:
        value = self.device.raw(self._plan.key)
        return value if isinstance(value, bool) else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._patch({self._plan.key: True})

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._patch({self._plan.key: False})
