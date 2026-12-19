"""Decide which Home Assistant entities a Sinum device gets.

Each device gets at most one *primary* entity (climate, light, cover, ...)
chosen by its type, plus *generic* entities derived from the catalog:

* read-only numbers      -> sensor (device class inferred from unit and name)
* read-only booleans     -> binary_sensor
* read-only enums        -> sensor (enum)
* writable enums         -> select   (configuration, disabled by default)
* writable numbers       -> number   (configuration, disabled by default)
* writable booleans      -> switch   (configuration, disabled by default)
* nested read-only data  -> sensor / binary_sensor ("pv.power")

Only properties actually present in the device payload produce entities, so
optional features (backlight, battery, ...) appear only where supported.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .model import PropMeta, SinumDevice

# --------------------------------------------------------------- primaries
LIGHT_TYPES = {"dimmer", "rgb_controller", "dimmer_rgb_integrator"}
SWITCH_TYPES = {"relay", "relay_integrator"}
COVER_TYPES = {"blind_controller", "blind_controller_integrator", "gate"}
CLIMATE_TYPES = {"thermostat", "temperature_regulator", "air_conditioner"}
CAMERA_TYPES = {"ip_camera", "nvr_camera", "onvif_camera"}

# Properties represented by the primary entity (not duplicated as extras).
PRIMARY_CONSUMES: dict[str, set[str]] = {
    "relay": {"state"},
    "relay_integrator": {"state"},
    "dimmer": {"state", "target_level", "current_level"},
    "rgb_controller": {"state", "brightness", "led_color", "white_temperature", "color_mode"},
    "dimmer_rgb_integrator": {"state", "brightness", "led_color", "white_temperature", "color_mode"},
    "blind_controller": {"current_opening", "target_opening", "current_tilt", "target_tilt"},
    "blind_controller_integrator": set(),
    "gate": {"state", "stopped_state"},
    "wicket": {"state"},
    "thermostat": {
        "target_temperature", "mode", "target_temperature_minimum", "target_temperature_maximum",
    },
    "temperature_regulator": {
        "target_temperature", "system_mode", "target_temperature_minimum", "target_temperature_maximum",
    },
    "air_conditioner": {
        "state", "mode", "target_temperature", "fan_speed", "vertical_swing_state",
        "horizontal_swing_state", "target_temperature_minimum", "target_temperature_maximum",
    },
    "alarm_zone": {"armed", "zone_status"},
    "button": {"action"},
}

# Main measurement of simple sensor devices: gets the device name (no suffix).
MAIN_KEY: dict[str, str] = {
    "temperature_sensor": "temperature",
    "humidity_sensor": "humidity",
    "pressure_sensor": "pressure",
    "co2_sensor": "co2",
    "light_sensor": "illuminance",
    "moisture_sensor": "moisture",
    "analog_input": "value",
    "opening_sensor": "open",
    "motion_sensor": "motion_detected",
    "flood_sensor": "flood_detected",
    "smoke_sensor": "smoke_detected",
    "two_state_input_sensor": "state",
    "two_state_output": "state",
}

# Common fields of every device object (handled by the entity/device registry).
BASE_KEYS = {
    "id", "type", "variant", "class", "name", "icon", "messages", "status", "labels", "tags",
    "room_id", "parent_id", "visible", "color", "voice_assistant_device_type", "purpose",
    "supervised_properties", "supervisors", "delayed_actions", "address", "software_version",
    "sub_id", "uuid", "associations", "favourite", "favorite",
}

# Never turned into entities.
SKIP_KEYS = BASE_KEYS | {
    "supported_temperature_units", "allowed_switch_modes", "allowed_trigger_signal_types",
    "allowed_lift_control_modes", "allowed_window_covering_types", "available_animations",
    "available_fan_speeds", "available_modes", "horizontal_swing_available_states",
    "vertical_swing_available_states", "animations", "schedules", "endpoint", "custom_device_id",
    "command_callback_function", "params_callback_function", "formula", "login", "password",
    "ip", "mac", "url", "url2", "url3", "port", "unit", "button_set", "led_strip_type",
    "configuration_completed", "mode_mutable", "confirm_time_mode", "schedule_id",
    "last_set_target_opening", "last_set_target_tilt", "raw_value", "active_animation",
}
SKIP_PATTERNS = (re.compile(r"_color$"), re.compile(r"callback"), re.compile(r"^backlight_"))

DIAGNOSTIC_KEYS = {
    "signal", "battery", "uptime", "dirt_level", "time_since_state_change", "time_since_motion",
    "output_temperature", "ambient_light_intensity", "software_status",
}

# Units whose read-only values are enabled by default.
IMPORTANT_UNITS = {
    "temperature", "%", "W", "kW", "Wh", "kWh", "MWh", "V", "A", "ppm", "lx", "Pa", "hPa", "bar",
    "m³", "m³/h", "L", "L/min", "L/h", "µg/m³", "VA", "var", "Hz", "rpm", "kvarh", "GJ", "MJ", "kJ",
}

BINARY_CLASSES = {
    "open": "opening",
    "is_window_open": "window",
    "motion_detected": "motion",
    "flood_detected": "moisture",
    "smoke_detected": "smoke",
    "high_temperature_detected": "heat",
    "tamper_detected": "tamper",
    "violated": "safety",
    "is_heating": "heat",
    "is_cooling": "cold",
    "charging": "battery_charging",
    "online": "connectivity",
}


@dataclass
class EntityPlan:
    """One entity to create."""

    platform: str
    key: str
    meta: PropMeta | None = None
    name: str | None = None  # None -> device name only
    enabled_default: bool = True
    category: str | None = None  # "config" | "diagnostic"
    device_class: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


def humanize(key: str) -> str:
    text = key.replace(".", " ").replace("_", " ").strip()
    text = re.sub(r"\bco2\b", "CO₂", text)
    text = re.sub(r"\b(iaq|aq|pv|dhw|pm25|pm10|cop|rgb|tvoc|ch)\b", lambda m: m.group(1).upper(), text)
    return text[:1].upper() + text[1:]


def _skip(key: str) -> bool:
    return key in SKIP_KEYS or any(p.search(key) for p in SKIP_PATTERNS)


def primary_platform(device: SinumDevice) -> str | None:
    dtype = device.type
    if dtype in SWITCH_TYPES:
        if device.has("state") and isinstance(device.raw("state"), bool):
            return "light" if device.purpose == "light" else "switch"
        return None
    if dtype in LIGHT_TYPES:
        return "light"
    if dtype in COVER_TYPES:
        return "cover"
    if dtype == "wicket":
        return "lock"
    if dtype in CLIMATE_TYPES and device.has("target_temperature"):
        # A regulator driven by a virtual thermostat is represented by that thermostat.
        if "managed_by_thermostat" in device.labels:
            return None
        return "climate"
    if dtype == "alarm_zone":
        return "alarm_control_panel"
    if dtype == "button" and device.has("action"):
        return "event"
    if dtype in CAMERA_TYPES:
        return "camera"
    return None


def is_internal_module(device: SinumDevice) -> bool:
    """Transceivers built into the central unit (WTP, SBUS, Modbus, TechRS...)."""
    return device.device_class == "system_module" and device.type.endswith("_transceiver")


def plan_entities(device: SinumDevice, *, config_entities: bool = True) -> list[EntityPlan]:
    plans = _plan_entities(device, config_entities=config_entities)
    if is_internal_module(device):
        for plan in plans:
            if plan.category is None:
                plan.category = "diagnostic"
            if plan.platform != "binary_sensor":
                plan.enabled_default = False
    return plans


def _plan_entities(device: SinumDevice, *, config_entities: bool = True) -> list[EntityPlan]:
    plans: list[EntityPlan] = []
    consumed: set[str] = set()

    primary = primary_platform(device)
    if primary:
        plans.append(EntityPlan(platform=primary, key="_primary"))
        consumed |= PRIMARY_CONSUMES.get(device.type, set())

    main_key = MAIN_KEY.get(device.type)

    for key, raw in device.data.items():
        if key in consumed or _skip(key):
            continue
        meta = device.prop(key)
        if meta is None:
            continue
        if meta.kind == "object":
            if isinstance(raw, dict):
                plans.extend(_nested_plans(device, key, meta, raw))
            continue
        plan = _plan_for_property(device, key, meta, raw, is_main=(key == main_key))
        if plan is None:
            continue
        if plan.category == "config" and not config_entities:
            continue
        plans.append(plan)
    return plans


def _plan_for_property(
    device: SinumDevice, key: str, meta: PropMeta, raw: Any, *, is_main: bool
) -> EntityPlan | None:
    name = None if is_main else humanize(key)
    diagnostic = key in DIAGNOSTIC_KEYS
    category = "diagnostic" if diagnostic else None

    if meta.read_only:
        if meta.kind == "boolean" or isinstance(raw, bool):
            return EntityPlan(
                "binary_sensor", key, meta, name,
                enabled_default=is_main or key in BINARY_CLASSES,
                category=category,
                device_class=BINARY_CLASSES.get(key),
            )
        if meta.kind in ("integer", "number"):
            if isinstance(raw, (list, dict)):
                return None
            enabled = is_main or (meta.unit in IMPORTANT_UNITS and key not in DIAGNOSTIC_KEYS)
            if key == "battery":
                enabled = True
            return EntityPlan("sensor", key, meta, name, enabled_default=enabled, category=category)
        if meta.kind == "string" and meta.options:
            return EntityPlan("sensor", key, meta, name, enabled_default=is_main, category=category,
                              extra={"enum": True})
        return None

    # writable -> configuration entities
    if meta.kind == "boolean":
        return EntityPlan("switch", key, meta, name, enabled_default=False, category="config")
    if meta.kind == "string" and meta.options:
        return EntityPlan("select", key, meta, name, enabled_default=False, category="config")
    if meta.kind in ("integer", "number") and not isinstance(raw, (list, dict)):
        return EntityPlan("number", key, meta, name, enabled_default=False, category="config")
    return None


def _nested_plans(device: SinumDevice, key: str, meta: PropMeta, raw: dict) -> list[EntityPlan]:
    plans: list[EntityPlan] = []
    for ckey, cmeta in meta.children.items():
        if ckey not in raw or _skip(ckey):
            continue
        full = f"{key}.{ckey}"
        value = raw[ckey]
        # nested children of writable objects are shown read-only
        if cmeta.kind == "boolean" or isinstance(value, bool):
            plans.append(EntityPlan("binary_sensor", full, cmeta, humanize(full), enabled_default=False))
        elif cmeta.kind in ("integer", "number") and isinstance(value, (int, float)):
            enabled = cmeta.unit in {"W", "kW", "kWh", "Wh", "V", "A", "temperature"}
            plans.append(EntityPlan("sensor", full, cmeta, humanize(full), enabled_default=enabled))
        elif cmeta.kind == "string" and cmeta.options:
            plans.append(EntityPlan("sensor", full, cmeta, humanize(full), enabled_default=False,
                                    extra={"enum": True}))
    return plans
