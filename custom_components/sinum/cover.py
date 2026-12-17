"""Covers: blind controllers, blind integrators and gates."""
from __future__ import annotations

from typing import Any

from homeassistant.components.cover import (
    ATTR_POSITION,
    ATTR_TILT_POSITION,
    CoverDeviceClass,
    CoverEntity,
    CoverEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import SinumConfigEntry, SinumCoordinator
from .entity import SinumEntity, entities_for
from .mapping import EntityPlan

WINDOW_COVERING_CLASS = {
    "roller_shade": CoverDeviceClass.SHUTTER,
    "tilt_blind": CoverDeviceClass.BLIND,
    "pergola": CoverDeviceClass.AWNING,
}
GATE_CLASS = {"garage_gate": CoverDeviceClass.GARAGE}


async def async_setup_entry(
    hass: HomeAssistant, entry: SinumConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    def factory(coordinator: SinumCoordinator, key: str, plan: EntityPlan):
        if coordinator.data.devices[key].type == "gate":
            return SinumGate(coordinator, key, plan)
        return SinumBlind(coordinator, key, plan)

    async_add_entities(entities_for(entry.runtime_data, "cover", factory))


class SinumBlind(SinumEntity, CoverEntity):
    """Blind controller or blind integrator (group)."""

    def __init__(self, coordinator: SinumCoordinator, device_key: str, plan: EntityPlan) -> None:
        super().__init__(coordinator, device_key, plan)
        self._attr_name = None
        device = self.device
        features = CoverEntityFeature.OPEN | CoverEntityFeature.CLOSE | CoverEntityFeature.STOP
        if device.has_command("open"):
            features |= CoverEntityFeature.SET_POSITION
        if device.has("current_tilt") or device.has("target_tilt") or "percent_tilt_control" in device.labels:
            features |= CoverEntityFeature.SET_TILT_POSITION
        self._attr_supported_features = features
        self._attr_device_class = WINDOW_COVERING_CLASS.get(device.raw("window_covering_type"), CoverDeviceClass.BLIND)
        self._attr_assumed_state = not device.has("current_opening")

    @property
    def current_cover_position(self) -> int | None:
        value = self.device.raw("current_opening")
        return int(value) if isinstance(value, (int, float)) else None

    @property
    def current_cover_tilt_position(self) -> int | None:
        value = self.device.raw("current_tilt")
        return int(value) if isinstance(value, (int, float)) else None

    @property
    def is_closed(self) -> bool | None:
        position = self.current_cover_position
        if position is None:
            description = self.device.raw("lift_position_description")
            if description == "all_closed":
                return True
            if isinstance(description, str) and description.startswith("all_open"):
                return False
            return None
        return position == 0

    @property
    def is_opening(self) -> bool:
        current, target = self.device.raw("current_opening"), self.device.raw("target_opening")
        return isinstance(current, int) and isinstance(target, int) and target > current

    @property
    def is_closing(self) -> bool:
        current, target = self.device.raw("current_opening"), self.device.raw("target_opening")
        return isinstance(current, int) and isinstance(target, int) and target < current

    async def async_open_cover(self, **kwargs: Any) -> None:
        await self._command("up")

    async def async_close_cover(self, **kwargs: Any) -> None:
        await self._command("down")

    async def async_stop_cover(self, **kwargs: Any) -> None:
        await self._command("stop")

    async def async_set_cover_position(self, **kwargs: Any) -> None:
        await self._command("open", int(kwargs[ATTR_POSITION]))

    async def async_set_cover_tilt_position(self, **kwargs: Any) -> None:
        await self._command("tilt", int(kwargs[ATTR_TILT_POSITION]))


class SinumGate(SinumEntity, CoverEntity):
    """Virtual gate (sliding, swing or garage)."""

    def __init__(self, coordinator: SinumCoordinator, device_key: str, plan: EntityPlan) -> None:
        super().__init__(coordinator, device_key, plan)
        self._attr_name = None
        self._attr_device_class = GATE_CLASS.get(self.device.variant, CoverDeviceClass.GATE)
        self._attr_supported_features = CoverEntityFeature.OPEN | CoverEntityFeature.CLOSE | CoverEntityFeature.STOP

    @property
    def _state(self) -> str | None:
        return self.device.raw("state")

    @property
    def is_closed(self) -> bool | None:
        state = self._state
        if state is None:
            return None
        if state == "no_move":
            return None  # stopped half-way: position unknown
        return state == "closed"

    @property
    def is_opening(self) -> bool:
        return self._state == "opening"

    @property
    def is_closing(self) -> bool:
        return self._state == "closing"

    async def async_open_cover(self, **kwargs: Any) -> None:
        await self._command("full_open")

    async def async_close_cover(self, **kwargs: Any) -> None:
        await self._command("close")

    async def async_stop_cover(self, **kwargs: Any) -> None:
        await self._command("stop")
