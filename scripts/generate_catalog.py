#!/usr/bin/env python3
"""Generate the Sinum device catalog from the official OpenAPI specification.

The Sinum local API (https://apidocs.sinum.tech) documents every device type with
typed properties, read-only flags, ranges, enums and units (including fixed-point
scaling such as "multiplied by 10"). This script turns that specification into a
compact ``catalog.json`` that the integration uses to build Home Assistant entities
without hand-writing a class for each of the ~200 device types.

Usage:
    python scripts/generate_catalog.py path/to/sinum-local.yaml

Writes:
    custom_components/sinum/catalog.json
    tests/fixtures/spec_examples.json   (example devices from the spec, for tests)
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CATALOG_OUT = ROOT / "custom_components" / "sinum" / "catalog.json"
EXAMPLES_OUT = ROOT / "tests" / "fixtures" / "spec_examples.json"

# Bus name used in schema names -> device "class" used by the API paths/objects.
BUS_TO_CLASS = {
    "WTP": "wtp",
    "TECH": "tech",
    "VIRTUAL": "virtual",
    "SBus": "sbus",
    "SLink": "slink",
    "SMesh": "smesh",
    "Lora": "lora",
    "Modbus": "modbus",
    "SystemModule": "system_module",
    "AlarmSystem": "alarm_system",
    "Video": "video",
    "CustomDeviceModule": "custom_device_module",
}

# Schemas without an example object in the spec: (type, variant) set by hand.
MANUAL_IDENTITY = {
    "Device.TECH.ParamContainer": ("parameters_container", "generic"),
    "Device.SBus.MpecValve": ("mpec_valve", "generic"),
    "Device.SBus.Buffer": ("buffer", "generic"),
    "Device.SBus.SwitchingValve": ("switching_valve", "generic"),
    "Device.Video.Camera": ("ip_camera", "generic"),
    "Device.Video.Nvr.Camera": ("nvr_camera", "generic"),
}

# Properties shared by every device that are handled explicitly by the integration.
BASE_SKIP = {
    "id", "type", "variant", "class", "name", "icon", "messages", "status", "labels",
    "tags", "room_id", "parent_id", "visible", "color", "voice_assistant_device_type",
    "purpose", "supervised_properties", "supervisors", "delayed_actions", "address",
    "software_version", "sub_id", "uuid", "associations", "favourite", "favorite",
}

UNIT_RE = re.compile(r"Unit:\s*(?:Unit:\s*)?([^\s<.,;]+(?:\s*\([^)]*\))?)", re.I)
MULT_RE = re.compile(r"multiplied by\s*([0-9]+)", re.I)
TAG_RE = re.compile(r"<[^>]+>")


def camel_to_snake(name: str) -> str:
    name = name.replace("RGB", "Rgb").replace("CO2", "Co2").replace("IAQ", "Iaq")
    name = name.replace("AQ", "Aq").replace("DHW", "Dhw").replace("IR", "Ir")
    name = re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()
    return name


class Spec:
    def __init__(self, data: dict) -> None:
        self.data = data
        self.schemas: dict = data["components"]["schemas"]
        self.examples: dict = data["components"].get("examples", {})

    def ref(self, ref: str) -> tuple[str, dict]:
        name = ref.split("/")[-1]
        return name, self.schemas[name]

    def flatten(self, schema: dict, depth: int = 0) -> dict:
        """Merge allOf chains into one object schema (properties + required)."""
        if depth > 20:
            return {"properties": {}, "required": []}
        if "$ref" in schema:
            _, target = self.ref(schema["$ref"])
            merged = self.flatten(target, depth + 1)
            extra = {k: v for k, v in schema.items() if k != "$ref"}
            if extra:
                merged = merge(merged, self.flatten(extra, depth + 1))
            return merged
        result = {"properties": {}, "required": []}
        for part in schema.get("allOf", []):
            result = merge(result, self.flatten(part, depth + 1))
        own = {k: v for k, v in schema.items() if k != "allOf"}
        result["properties"].update(own.get("properties", {}))
        result["required"] += own.get("required", [])
        for key in ("type", "enum", "description", "readOnly", "items", "minimum", "maximum",
                    "multipleOf", "oneOf", "x-eu-step", "x-us-step"):
            if key in own:
                result[key] = own[key]
        return result


def merge(a: dict, b: dict) -> dict:
    out = dict(a)
    out["properties"] = {**a.get("properties", {}), **b.get("properties", {})}
    out["required"] = list(dict.fromkeys(a.get("required", []) + b.get("required", [])))
    for k, v in b.items():
        if k not in ("properties", "required"):
            out[k] = v
    return out


def clean(text: str | None) -> str:
    if not text:
        return ""
    text = TAG_RE.sub(" ", text).replace("**", "").replace("`", "")
    return re.sub(r"\s+", " ", text).strip()


def parse_unit(description: str, schema: dict) -> tuple[str | None, float]:
    """Return (unit, scale) where real_value = raw_value * scale."""
    unit = None
    m = UNIT_RE.search(description)
    if m:
        unit = m.group(1).strip()
    scale = 1.0
    mm = MULT_RE.search(description)
    if mm:
        scale = 1.0 / float(mm.group(1))
    elif isinstance(schema.get("multipleOf"), (int, float)) and schema["multipleOf"] < 1:
        scale = float(schema["multipleOf"])
    return normalize_unit(unit), scale


def normalize_unit(unit: str | None) -> str | None:
    if not unit:
        return None
    u = unit.strip().rstrip(".").lower()
    u = re.sub(r"\s*\(depending on region\)$", "", u)
    if u in ("no", "int", "unit:"):
        return None
    table = {
        "rh%": "%", "kw/h": "kWh", "revolutions": "rpm", "kelvins": "K", "milliseconds": "ms",
        "watt": "W", "litres/minute": "L/min", "litres": "L", "liters": "L",
        "lx/fc": "lx", "m3/ft3": "m³", "pascals/psi": "Pa", "pascal/psi": "Pa",
        "hpa/inhg": "hPa", "angle(degrees)": "°", "kj/h": "kJ/h", "kj": "kJ", "kg": "kg",
        "kg/h": "kg/h",
        "°c/°f": "temperature", "°c": "temperature", "°f": "temperature", "c": "temperature",
        "%": "%", "percent": "%",
        "w": "W", "kw": "kW", "mw": "mW", "wh": "Wh", "kwh": "kWh", "mwh": "MWh",
        "va": "VA", "var": "var", "kvar": "kvar", "kvarh": "kvarh", "kva": "kVA",
        "v": "V", "mv": "mV", "a": "A", "ma": "mA", "hz": "Hz",
        "seconds": "s", "second": "s", "s": "s", "minutes": "min", "minute": "min", "min": "min",
        "hours": "h", "hour": "h", "h": "h", "days": "d", "day": "d", "ms": "ms",
        "0,1s": "ds", "0.1s": "ds",
        "ppm": "ppm", "ppb": "ppb", "lux": "lx", "lx": "lx", "hpa": "hPa", "pa": "Pa", "bar": "bar",
        "m3": "m³", "m³": "m³", "l": "L", "l/h": "L/h", "m3/h": "m³/h", "m³/h": "m³/h",
        "l/min": "L/min", "dbm": "dBm", "rpm": "rpm", "µg/m3": "µg/m³", "μg/m3": "µg/m³",
        "ug/m3": "µg/m³", "µg/m³": "µg/m³", "gj": "GJ", "mj": "MJ", "k": "K", "pln": None,
    }
    return table.get(u, unit.strip().rstrip("."))


def describe_property(spec: Spec, name: str, raw: dict) -> dict | None:
    sch = spec.flatten(raw)
    if "$ref" in raw:
        sch = spec.flatten(raw)
    desc = clean(sch.get("description") or raw.get("description"))
    ptype = sch.get("type")
    if not ptype and sch.get("enum"):
        ptype = "string"
    if not ptype and sch.get("properties"):
        ptype = "object"
    info: dict = {"t": ptype or "unknown"}
    if raw.get("readOnly") or sch.get("readOnly"):
        info["ro"] = True
    if sch.get("enum"):
        info["enum"] = sch["enum"]
    if ptype in ("integer", "number"):
        unit, scale = parse_unit(desc, sch)
        if unit:
            info["unit"] = unit
        if scale != 1.0:
            info["scale"] = scale
        for k, short in (("minimum", "min"), ("maximum", "max")):
            if k in sch:
                info[short] = sch[k]
        if "x-eu-step" in sch:
            info["step"] = sch["x-eu-step"]
    if ptype == "object" and sch.get("properties"):
        children = {}
        for cname, craw in sch["properties"].items():
            child = describe_property(spec, cname, craw)
            if child and child["t"] in ("integer", "number", "boolean", "string"):
                children[cname] = child
        if children:
            info["props"] = children
    if ptype == "array":
        items = sch.get("items") or {}
        if "enum" in items:
            info["items_enum"] = items["enum"]
    return info


def device_identity(spec: Spec, schema_name: str) -> tuple[str, str] | None:
    if schema_name in MANUAL_IDENTITY:
        return MANUAL_IDENTITY[schema_name]
    example = spec.examples.get(schema_name, {}).get("value") or {}
    if "type" in example:
        return example["type"], example.get("variant", "generic")
    return None


def build_devices(spec: Spec) -> tuple[dict, dict]:
    catalog: dict = {}
    examples: dict = {}
    for bus, cls in BUS_TO_CLASS.items():
        oneof = spec.schemas.get(f"Device.{bus}.OneOf", {})
        for ref in oneof.get("oneOf", []):
            schema_name = ref["$ref"].split("/")[-1]
            ident = device_identity(spec, schema_name)
            if not ident:
                print(f"WARN: no identity for {schema_name}", file=sys.stderr)
                continue
            dtype, variant = ident
            flat = spec.flatten(spec.schemas[schema_name])
            props = {}
            for pname, praw in flat["properties"].items():
                if pname in BASE_SKIP:
                    continue
                info = describe_property(spec, pname, praw)
                if info:
                    props[pname] = info
            key = f"{cls}/{dtype}/{variant}"
            entry = catalog.get(key)
            if entry:  # several schemas (e.g. single/multiple inverter) -> union of props
                entry["props"].update(props)
                entry["schemas"].append(schema_name)
            else:
                catalog[key] = {"schemas": [schema_name], "props": props}
            example = spec.examples.get(schema_name, {}).get("value")
            if example:
                examples[schema_name] = example
    return catalog, examples


def build_commands(spec: Spec) -> dict:
    """class -> device type -> command -> body kind ("none", "number", "array", ...)."""
    out: dict = {}
    for bus, cls in BUS_TO_CLASS.items():
        oneof = spec.schemas.get(f"DeviceCommand.{bus}.OneOf", {})
        for ref in oneof.get("oneOf", []):
            schema_name = ref["$ref"].split("/")[-1]
            parts = schema_name.split(".")
            if len(parts) < 4:
                continue
            type_camel = parts[2]
            sch = spec.flatten(spec.schemas[schema_name])
            desc = clean(sch.get("description") or spec.schemas[schema_name].get("description"))
            m = re.search(r"Command:\s*([a-z0-9_]+)", desc)
            if not m:
                continue
            command = m.group(1)
            body_prop = sch.get("properties", {}).get(command)
            body = "none"
            if body_prop:
                bp = spec.flatten(body_prop)
                body = bp.get("type") or ("enum" if bp.get("enum") else "any")
            dtype = "any" if type_camel == "Any" else camel_to_snake(type_camel)
            out.setdefault(cls, {}).setdefault(dtype, {})[command] = body
    return out


def main() -> None:
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(1)
    data = yaml.load(Path(sys.argv[1]).read_text(encoding="utf-8"), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
    spec = Spec(data)
    devices, examples = build_devices(spec)
    catalog = {
        "api_version": data["info"]["version"],
        "devices": devices,
        "commands": build_commands(spec),
    }
    CATALOG_OUT.parent.mkdir(parents=True, exist_ok=True)
    CATALOG_OUT.write_text(json.dumps(catalog, ensure_ascii=False, separators=(",", ":"), sort_keys=True), encoding="utf-8")
    EXAMPLES_OUT.parent.mkdir(parents=True, exist_ok=True)
    EXAMPLES_OUT.write_text(json.dumps(examples, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    n_cmd = sum(len(c) for t in catalog["commands"].values() for c in t.values())
    print(f"API {catalog['api_version']}: {len(devices)} device kinds, {n_cmd} commands, {len(examples)} examples")


if __name__ == "__main__":
    main()
