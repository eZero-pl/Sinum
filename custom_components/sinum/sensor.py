"""Sensors for Sinum device properties."""
from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_CREATE_CONFIG_ENTITIES, DEFAULT_CREATE_CONFIG_ENTITIES
from .coordinator import SinumConfigEntry, SinumCoordinator
from .entity import SinumEntity, entities_for
from .mapping import EntityPlan

UNIT_CLASS: dict[str, SensorDeviceClass] = {
    "W": SensorDeviceClass.POWER,
    "kW": SensorDeviceClass.POWER,
    "mW": SensorDeviceClass.POWER,
    "Wh": SensorDeviceClass.ENERGY,
    "kWh": SensorDeviceClass.ENERGY,
    "MWh": SensorDeviceClass.ENERGY,
    "GJ": SensorDeviceClass.ENERGY,
    "MJ": SensorDeviceClass.ENERGY,
    "kJ": SensorDeviceClass.ENERGY,
    "V": SensorDeviceClass.VOLTAGE,
    "mV": SensorDeviceClass.VOLTAGE,
    "A": SensorDeviceClass.CURRENT,
    "mA": SensorDeviceClass.CURRENT,
    "Hz": SensorDeviceClass.FREQUENCY,
    "VA": SensorDeviceClass.APPARENT_POWER,
    "var": SensorDeviceClass.REACTIVE_POWER,
    "kvarh": SensorDeviceClass.REACTIVE_ENERGY,
    "lx": SensorDeviceClass.ILLUMINANCE,
    "Pa": SensorDeviceClass.PRESSURE,
    "hPa": SensorDeviceClass.PRESSURE,
    "bar": SensorDeviceClass.PRESSURE,
    "s": SensorDeviceClass.DURATION,
    "ms": SensorDeviceClass.DURATION,
    "min": SensorDeviceClass.DURATION,
    "h": SensorDeviceClass.DURATION,
    "d": SensorDeviceClass.DURATION,
    "m³/h": SensorDeviceClass.VOLUME_FLOW_RATE,
    "L/min": SensorDeviceClass.VOLUME_FLOW_RATE,
    "L/h": SensorDeviceClass.VOLUME_FLOW_RATE,
}
HA_UNIT = {"ds": "s", "°": "°", "kJ/h": "kJ/h", "kg/h": "kg/h"}


def describe(plan: EntityPlan, temperature_unit: str) -> dict[str, Any]:
    """Device class, unit and state class for a numeric property."""
    meta = plan.meta
    key = plan.key.lower()
    leaf = key.rsplit(".", 1)[-1]
    unit = meta.unit if meta else None
    out: dict[str, Any] = {"unit": HA_UNIT.get(unit, unit), "device_class": None, "state_class": None}

    if unit == "temperature":
        out.update(unit=temperature_unit, device_class=SensorDeviceClass.TEMPERATURE)
    elif unit == "%":
        if leaf == "battery" or leaf.endswith("battery_level") or leaf == "soc":
            out["device_class"] = SensorDeviceClass.BATTERY
        elif "humidity" in leaf:
            out["device_class"] = SensorDeviceClass.HUMIDITY
        elif "moisture" in leaf:
            out["device_class"] = SensorDeviceClass.MOISTURE
    elif unit == "ppm" and "co2" in leaf:
        out["device_class"] = SensorDeviceClass.CO2
    elif unit == "µg/m³":
        if "pm10" in leaf:
            out["device_class"] = SensorDeviceClass.PM10
        elif "pm1" in leaf and "pm10" not in leaf:
            out["device_class"] = SensorDeviceClass.PM1
        elif "pm2" in leaf:
            out["device_class"] = SensorDeviceClass.PM25
    elif unit == "m³":
        out["device_class"] = SensorDeviceClass.GAS if "gas" in key else SensorDeviceClass.WATER
    elif unit == "L":
        out["device_class"] = SensorDeviceClass.WATER
    elif unit in UNIT_CLASS:
        out["device_class"] = UNIT_CLASS[unit]

    dc = out["device_class"]
    if dc in (SensorDeviceClass.ENERGY, SensorDeviceClass.REACTIVE_ENERGY, SensorDeviceClass.GAS,
              SensorDeviceClass.WATER):
        if "yesterday" in leaf or "last" in leaf:
            out["state_class"] = None
        elif any(w in leaf for w in ("total", "today", "consumed", "produced", "imported", "exported",
                                     "charged", "discharged", "counter", "meter")):
            out["state_class"] = SensorStateClass.TOTAL_INCREASING
        else:
            out["state_class"] = SensorStateClass.TOTAL
    elif dc == SensorDeviceClass.DURATION:
        out["state_class"] = None
    elif plan.meta and plan.meta.kind in ("integer", "number"):
        out["state_class"] = SensorStateClass.MEASUREMENT
    return out


async def async_setup_entry(
    hass: HomeAssistant, entry: SinumConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    config = entry.options.get(CONF_CREATE_CONFIG_ENTITIES, DEFAULT_CREATE_CONFIG_ENTITIES)
    async_add_entities(entities_for(coordinator, "sensor", SinumSensor, config_entities=config))


class SinumSensor(SinumEntity, SensorEntity):
    """A read-only property of a Sinum device."""

    def __init__(self, coordinator: SinumCoordinator, device_key: str, plan: EntityPlan) -> None:
        super().__init__(coordinator, device_key, plan)
        if plan.extra.get("enum"):
            self._attr_device_class = SensorDeviceClass.ENUM
            self._attr_options = list(plan.meta.options or [])
            self._is_enum = True
            return
        self._is_enum = False
        spec = describe(plan, self.temperature_unit)
        self._attr_native_unit_of_measurement = spec["unit"]
        self._attr_device_class = spec["device_class"]
        self._attr_state_class = spec["state_class"]
        if plan.meta and plan.meta.scale and plan.meta.scale < 1:
            decimals = len(f"{plan.meta.scale:.6f}".rstrip("0").split(".")[1])
            self._attr_suggested_display_precision = min(decimals, 3)

    @property
    def native_value(self) -> Any:
        value = self.device.value(self._plan.key)
        if self._is_enum:
            return value if value in (self._attr_options or []) else None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return value
