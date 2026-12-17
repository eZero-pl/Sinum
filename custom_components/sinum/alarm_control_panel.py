"""Alarm zones (Satel integration and the virtual alarm system)."""
from __future__ import annotations

from homeassistant.components.alarm_control_panel import (
    AlarmControlPanelEntity,
    AlarmControlPanelEntityFeature,
    AlarmControlPanelState,
    CodeFormat,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import SinumConfigEntry, SinumCoordinator
from .entity import SinumEntity, entities_for
from .mapping import EntityPlan

STATUS_TO_STATE = {
    "armed": AlarmControlPanelState.ARMED_AWAY,
    "disarmed": AlarmControlPanelState.DISARMED,
    "entry_time": AlarmControlPanelState.PENDING,
    "exit_time": AlarmControlPanelState.ARMING,
    "violated": AlarmControlPanelState.TRIGGERED,
    "fire": AlarmControlPanelState.TRIGGERED,
    "emergency": AlarmControlPanelState.TRIGGERED,
    "flooding": AlarmControlPanelState.TRIGGERED,
}


async def async_setup_entry(
    hass: HomeAssistant, entry: SinumConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities(entities_for(entry.runtime_data, "alarm_control_panel", SinumAlarmZone))


class SinumAlarmZone(SinumEntity, AlarmControlPanelEntity):
    """An alarm zone. The PIN is passed to the central unit, never stored."""

    _attr_supported_features = AlarmControlPanelEntityFeature.ARM_AWAY
    _attr_code_format = CodeFormat.NUMBER
    _attr_code_arm_required = True

    def __init__(self, coordinator: SinumCoordinator, device_key: str, plan: EntityPlan) -> None:
        super().__init__(coordinator, device_key, plan)
        self._attr_name = None

    @property
    def alarm_state(self) -> AlarmControlPanelState | None:
        status = self.device.raw("zone_status")
        if status in STATUS_TO_STATE:
            return STATUS_TO_STATE[status]
        armed = self.device.raw("armed")
        if isinstance(armed, bool):
            return AlarmControlPanelState.ARMED_AWAY if armed else AlarmControlPanelState.DISARMED
        return None

    @staticmethod
    def _require(code: str | None) -> str:
        if not code or not code.isdigit() or not 4 <= len(code) <= 8:
            raise ServiceValidationError("Enter the 4-8 digit alarm PIN")
        return code

    async def async_alarm_arm_away(self, code: str | None = None) -> None:
        await self._command("arm", self._require(code))

    async def async_alarm_disarm(self, code: str | None = None) -> None:
        await self._command("disarm", self._require(code))
