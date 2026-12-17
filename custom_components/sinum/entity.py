"""Base entity for Sinum devices."""
from __future__ import annotations

from typing import Any

from homeassistant.const import EntityCategory, UnitOfTemperature
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER
from .coordinator import SinumCoordinator
from .mapping import EntityPlan, humanize
from .model import SinumDevice


def hub_identifier(coordinator: SinumCoordinator) -> tuple[str, str]:
    return (DOMAIN, coordinator.data.uid or coordinator.config_entry.entry_id)


def parent_identifier(coordinator: SinumCoordinator, parent_key: str) -> tuple[str, str]:
    return (DOMAIN, f"{coordinator.data.uid}_parent_{parent_key}")


def device_identifier(coordinator: SinumCoordinator, device_key: str) -> tuple[str, str]:
    return (DOMAIN, f"{coordinator.data.uid}_{device_key}")


def model_name(device: SinumDevice) -> str:
    model = humanize(device.type)
    if device.variant != "generic":
        model += f" ({humanize(device.variant)})"
    return model


class SinumEntity(CoordinatorEntity[SinumCoordinator]):
    """Entity bound to one Sinum device (and optionally one of its properties)."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: SinumCoordinator, device_key: str, plan: EntityPlan) -> None:
        super().__init__(coordinator)
        self._device_key = device_key
        self._plan = plan
        device = self.device
        suffix = "" if plan.key == "_primary" else f"_{plan.key}"
        self._attr_unique_id = f"{coordinator.data.uid}_{device_key}{suffix}"
        self._attr_name = plan.name
        self._attr_entity_registry_enabled_default = plan.enabled_default
        if plan.category == "config":
            self._attr_entity_category = EntityCategory.CONFIG
        elif plan.category == "diagnostic":
            self._attr_entity_category = EntityCategory.DIAGNOSTIC

        parent_key = f"{device.device_class}:{device.parent_id}" if device.parent_id else None
        via = (
            parent_identifier(coordinator, parent_key)
            if parent_key and parent_key in coordinator.data.parents
            else hub_identifier(coordinator)
        )
        info = DeviceInfo(
            identifiers={device_identifier(coordinator, device_key)},
            name=device.name,
            manufacturer=MANUFACTURER,
            model=model_name(device),
            via_device=via,
        )
        if sw := device.data.get("software_version"):
            info["sw_version"] = str(sw)
        if area := coordinator.data.room_name(device.room_id):
            info["suggested_area"] = area
        self._attr_device_info = info

    @property
    def device(self) -> SinumDevice:
        return self.coordinator.data.devices[self._device_key]

    @property
    def available(self) -> bool:
        return (
            super().available
            and self._device_key in self.coordinator.data.devices
            and self.device.available
        )

    @property
    def temperature_unit(self) -> str:
        return UnitOfTemperature.FAHRENHEIT if self.coordinator.data.region == "us" else UnitOfTemperature.CELSIUS

    async def _command(self, command: str, value: Any = None) -> None:
        await self.coordinator.async_command(self.device, command, value)

    async def _patch(self, changes: dict[str, Any]) -> None:
        await self.coordinator.async_patch(self.device, changes)


def entities_for(coordinator: SinumCoordinator, platform: str, factory, *, config_entities: bool = True) -> list:
    """Create entities of one platform for all devices."""
    from .mapping import plan_entities

    result = []
    for key, device in coordinator.data.devices.items():
        for plan in plan_entities(device, config_entities=config_entities):
            if plan.platform != platform:
                continue
            entity = factory(coordinator, key, plan)
            if entity is not None:
                result.append(entity)
    return result
