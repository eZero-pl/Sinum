"""Buttons that activate Sinum scenes."""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import SinumConfigEntry, SinumCoordinator
from .entity import hub_identifier


async def async_setup_entry(
    hass: HomeAssistant, entry: SinumConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(SinumSceneButton(coordinator, scene_id) for scene_id in coordinator.data.scenes)


class SinumSceneButton(CoordinatorEntity[SinumCoordinator], ButtonEntity):
    """Activates a scene defined on the central unit."""

    _attr_has_entity_name = True
    _attr_icon = "mdi:palette"

    def __init__(self, coordinator: SinumCoordinator, scene_id: int) -> None:
        super().__init__(coordinator)
        self._scene_id = scene_id
        scene = coordinator.data.scenes[scene_id]
        self._attr_unique_id = f"{coordinator.data.uid}_scene_{scene_id}"
        self._attr_name = f"Scene {scene.get('name') or scene_id}"
        self._attr_device_info = DeviceInfo(identifiers={hub_identifier(coordinator)})

    @property
    def available(self) -> bool:
        scene = self.coordinator.data.scenes.get(self._scene_id)
        return super().available and scene is not None and scene.get("enabled", True) is not False

    async def async_press(self) -> None:
        await self.coordinator.async_activate_scene(self._scene_id)
