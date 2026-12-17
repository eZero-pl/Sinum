"""Climate: virtual thermostats, temperature regulators and air conditioners."""
from __future__ import annotations

from typing import Any

from homeassistant.components.climate import (
    ATTR_TEMPERATURE,
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import SinumConfigEntry, SinumCoordinator
from .entity import SinumEntity, entities_for
from .mapping import EntityPlan

# Sinum target_temperature_mode.current <-> HA preset
PRESET_SCHEDULE = "schedule"
PRESET_MANUAL = "manual"
PRESET_TEMPORARY = "temporary"
MODE_TO_PRESET = {"schedule": PRESET_SCHEDULE, "constant": PRESET_MANUAL, "time_limited": PRESET_TEMPORARY}

THERMOSTAT_HVAC = {"heating": HVACMode.HEAT, "cooling": HVACMode.COOL, "off": HVACMode.OFF}
AC_HVAC = {
    "off": HVACMode.OFF,
    "automatic": HVACMode.AUTO,
    "cooling": HVACMode.COOL,
    "heating": HVACMode.HEAT,
    "fan": HVACMode.FAN_ONLY,
    "drying": HVACMode.DRY,
}
AC_PRESETS = ("ion", "eco")


async def async_setup_entry(
    hass: HomeAssistant, entry: SinumConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    def factory(coordinator: SinumCoordinator, key: str, plan: EntityPlan):
        dtype = coordinator.data.devices[key].type
        if dtype == "air_conditioner":
            return SinumAirConditioner(coordinator, key, plan)
        return SinumThermostat(coordinator, key, plan)

    async_add_entities(entities_for(entry.runtime_data, "climate", factory))


class _SinumClimateBase(SinumEntity, ClimateEntity):
    _attr_target_temperature_step = 0.1
    _current_key = "temperature"

    def __init__(self, coordinator: SinumCoordinator, device_key: str, plan: EntityPlan) -> None:
        super().__init__(coordinator, device_key, plan)
        self._attr_name = None
        self._attr_temperature_unit = self.temperature_unit

    @property
    def min_temp(self) -> float:
        value = self.device.temperature("target_temperature_minimum")
        return value if value is not None else 5.0

    @property
    def max_temp(self) -> float:
        value = self.device.temperature("target_temperature_maximum")
        return value if value is not None else 35.0

    @property
    def current_temperature(self) -> float | None:
        for key in (self._current_key, "temperature", "room_temperature"):
            if self.device.has(key):
                return self.device.temperature(key)
        return None

    @property
    def target_temperature(self) -> float | None:
        return self.device.temperature("target_temperature")

    async def async_set_temperature(self, **kwargs: Any) -> None:
        if (temperature := kwargs.get(ATTR_TEMPERATURE)) is None:
            return
        await self._command("set_target_temperature", self.device.temperature_raw("target_temperature", temperature))


class SinumThermostat(_SinumClimateBase):
    """Virtual thermostat or a room temperature regulator."""

    def __init__(self, coordinator: SinumCoordinator, device_key: str, plan: EntityPlan) -> None:
        super().__init__(coordinator, device_key, plan)
        device = self.device
        self._mode_key = "mode" if device.type == "thermostat" else "system_mode"
        options = (device.prop(self._mode_key).options if device.prop(self._mode_key) else None) or []
        modes = [THERMOSTAT_HVAC[o] for o in options if o in THERMOSTAT_HVAC]
        self._attr_hvac_modes = modes or [HVACMode.HEAT]
        features = ClimateEntityFeature.TARGET_TEMPERATURE
        if HVACMode.OFF in self._attr_hvac_modes:
            features |= ClimateEntityFeature.TURN_OFF | ClimateEntityFeature.TURN_ON
        presets = []
        if device.has_command("enable_schedule_mode"):
            presets.append(PRESET_SCHEDULE)
        if device.has_command("enable_constant_mode"):
            presets.append(PRESET_MANUAL)
        if presets and isinstance(device.raw("target_temperature_mode"), dict):
            presets.append(PRESET_TEMPORARY)
            self._attr_preset_modes = presets
            features |= ClimateEntityFeature.PRESET_MODE
        self._attr_supported_features = features

    @property
    def current_humidity(self) -> float | None:
        value = self.device.value("humidity")
        return round(value) if isinstance(value, (int, float)) else None

    @property
    def hvac_mode(self) -> HVACMode | None:
        mode = self.device.raw(self._mode_key)
        if mode is None:
            return HVACMode.HEAT
        return THERMOSTAT_HVAC.get(mode)

    @property
    def hvac_action(self) -> HVACAction | None:
        mode = self.hvac_mode
        if mode == HVACMode.OFF:
            return HVACAction.OFF
        state = self.device.raw("state")
        if not isinstance(state, bool):
            return None
        if not state:
            return HVACAction.IDLE
        return HVACAction.COOLING if mode == HVACMode.COOL else HVACAction.HEATING

    @property
    def preset_mode(self) -> str | None:
        ttm = self.device.raw("target_temperature_mode")
        if isinstance(ttm, dict):
            return MODE_TO_PRESET.get(ttm.get("current"))
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        ttm = self.device.raw("target_temperature_mode")
        if isinstance(ttm, dict) and ttm.get("current") == "time_limited":
            return {"remaining_time_min": ttm.get("remaining_time")}
        return {}

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        reverse = {v: k for k, v in THERMOSTAT_HVAC.items()}
        mode = reverse.get(hvac_mode)
        if mode is None:
            return
        if self.device.has_command("set_mode"):
            await self._command("set_mode", mode)
        else:
            await self._patch({self._mode_key: mode})

    async def async_turn_on(self) -> None:
        options = [m for m in self._attr_hvac_modes if m != HVACMode.OFF]
        if options:
            await self.async_set_hvac_mode(options[0])

    async def async_turn_off(self) -> None:
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        if preset_mode == PRESET_SCHEDULE:
            await self._command("enable_schedule_mode")
        elif preset_mode == PRESET_MANUAL:
            raw = self.device.raw("target_temperature")
            await self._command("enable_constant_mode", raw)
        # PRESET_TEMPORARY is set by the panel or the Sinum app (needs a duration)


class SinumAirConditioner(_SinumClimateBase):
    """Air conditioner exposed through a custom device module."""

    _current_key = "room_temperature"

    def __init__(self, coordinator: SinumCoordinator, device_key: str, plan: EntityPlan) -> None:
        super().__init__(coordinator, device_key, plan)
        device = self.device
        available = device.raw("available_modes") or (device.prop("mode").options if device.prop("mode") else [])
        modes = [AC_HVAC[m] for m in available if m in AC_HVAC]
        if HVACMode.OFF not in modes:
            modes.insert(0, HVACMode.OFF)
        self._attr_hvac_modes = modes
        features = (
            ClimateEntityFeature.TARGET_TEMPERATURE | ClimateEntityFeature.TURN_ON | ClimateEntityFeature.TURN_OFF
        )
        fans = device.raw("available_fan_speeds")
        if isinstance(fans, list) and fans:
            self._attr_fan_modes = fans
            features |= ClimateEntityFeature.FAN_MODE
        swings = device.raw("vertical_swing_available_states")
        if isinstance(swings, list) and swings:
            self._attr_swing_modes = swings
            features |= ClimateEntityFeature.SWING_MODE
        hswings = device.raw("horizontal_swing_available_states")
        if isinstance(hswings, list) and hswings:
            self._attr_swing_horizontal_modes = hswings
            features |= ClimateEntityFeature.SWING_HORIZONTAL_MODE
        presets = [p for p in AC_PRESETS if p in (available or [])]
        if presets:
            self._attr_preset_modes = ["none", *presets]
            features |= ClimateEntityFeature.PRESET_MODE
        self._attr_supported_features = features
        precision = device.temperature("precision")
        if precision:
            self._attr_target_temperature_step = precision

    @property
    def hvac_mode(self) -> HVACMode | None:
        if self.device.raw("state") is False:
            return HVACMode.OFF
        mode = self.device.raw("mode")
        if mode in AC_PRESETS:
            return HVACMode.AUTO
        return AC_HVAC.get(mode)

    @property
    def preset_mode(self) -> str | None:
        if not self._attr_preset_modes:
            return None
        mode = self.device.raw("mode")
        return mode if mode in AC_PRESETS else "none"

    @property
    def fan_mode(self) -> str | None:
        return self.device.raw("fan_speed")

    @property
    def swing_mode(self) -> str | None:
        return self.device.raw("vertical_swing_state")

    @property
    def swing_horizontal_mode(self) -> str | None:
        return self.device.raw("horizontal_swing_state")

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        if hvac_mode == HVACMode.OFF:
            await self._command("turn_off")
            return
        reverse = {v: k for k, v in AC_HVAC.items()}
        if self.device.raw("state") is False:
            await self._command("turn_on")
        await self._command("set_mode", reverse[hvac_mode])

    async def async_turn_on(self) -> None:
        await self._command("turn_on")

    async def async_turn_off(self) -> None:
        await self._command("turn_off")

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        await self._command("set_fan_speed", fan_mode)

    async def async_set_swing_mode(self, swing_mode: str) -> None:
        await self._command("set_vertical_swing", swing_mode)

    async def async_set_swing_horizontal_mode(self, swing_horizontal_mode: str) -> None:
        await self._command("set_horizontal_swing", swing_horizontal_mode)

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        if preset_mode == "none":
            await self._command("set_mode", "automatic")
        else:
            await self._command("set_mode", preset_mode)
