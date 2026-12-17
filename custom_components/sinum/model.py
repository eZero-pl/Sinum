"""Device model: catalog lookup and value conversion.

The catalog (catalog.json) is generated from the official OpenAPI spec by
scripts/generate_catalog.py. For every (class, type, variant) it lists the
device properties with their type, read-only flag, unit, fixed-point scale,
range and enum values, plus the commands each device type accepts.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .const import STATUS_AVAILABLE

CATALOG_PATH = Path(__file__).parent / "catalog.json"


class Catalog:
    """Read-only view over catalog.json."""

    def __init__(self, data: dict[str, Any]) -> None:
        self.api_version: str = data.get("api_version", "?")
        self._devices: dict[str, dict] = data.get("devices", {})
        self._commands: dict[str, dict] = data.get("commands", {})
        self._by_type: dict[tuple[str, str], list[str]] = {}
        for key in self._devices:
            cls, dtype, _ = key.split("/")
            self._by_type.setdefault((cls, dtype), []).append(key)

    @classmethod
    def load(cls) -> Catalog:
        """Blocking load - call from an executor."""
        return cls(json.loads(CATALOG_PATH.read_text(encoding="utf-8")))

    def props(self, device_class: str, dtype: str, variant: str | None) -> dict[str, dict]:
        """Property metadata, falling back to the generic or any variant."""
        for key in (f"{device_class}/{dtype}/{variant or 'generic'}", f"{device_class}/{dtype}/generic"):
            if key in self._devices:
                return self._devices[key]["props"]
        merged: dict[str, dict] = {}
        for key in self._by_type.get((device_class, dtype), []):
            merged.update(self._devices[key]["props"])
        if merged:
            return merged
        # Unknown class (newer firmware): borrow the type from any other class.
        for (_cls, t), keys in self._by_type.items():
            if t == dtype:
                return self._devices[keys[0]]["props"]
        return {}

    def commands(self, device_class: str, dtype: str) -> dict[str, str]:
        by_class = self._commands.get(device_class, {})
        result = dict(by_class.get("any", {}))
        result.update(by_class.get(dtype, {}))
        return result

    def is_known(self, device_class: str, dtype: str) -> bool:
        return (device_class, dtype) in self._by_type


@dataclass
class PropMeta:
    """Metadata of one device property (possibly nested: 'pv.power')."""

    key: str
    kind: str  # boolean | integer | number | string | array | object | unknown
    read_only: bool = False
    unit: str | None = None
    scale: float = 1.0
    minimum: float | None = None
    maximum: float | None = None
    step: float | None = None
    options: list[str] | None = None
    children: dict[str, PropMeta] = field(default_factory=dict)

    @classmethod
    def from_catalog(cls, key: str, info: dict[str, Any]) -> PropMeta:
        meta = cls(
            key=key,
            kind=info.get("t", "unknown"),
            read_only=bool(info.get("ro")),
            unit=info.get("unit"),
            scale=float(info.get("scale", 1.0)),
            minimum=info.get("min"),
            maximum=info.get("max"),
            step=info.get("step"),
            options=info.get("enum"),
        )
        for ckey, cinfo in (info.get("props") or {}).items():
            meta.children[ckey] = cls.from_catalog(f"{key}.{ckey}", cinfo)
        return meta

    @classmethod
    def guess(cls, key: str, value: Any) -> PropMeta | None:
        """Metadata for a property missing from the catalog (newer firmware)."""
        if isinstance(value, bool):
            return cls(key=key, kind="boolean", read_only=True)
        if isinstance(value, (int, float)):
            return cls(key=key, kind="number", read_only=True)
        return None

    def to_value(self, raw: Any) -> Any:
        if raw is None:
            return None
        if self.kind in ("integer", "number") and isinstance(raw, (int, float)) and not isinstance(raw, bool):
            value = raw * self.scale
            return round(value, 6) if self.scale != 1.0 else raw
        return raw

    def to_raw(self, value: Any) -> Any:
        if self.kind in ("integer", "number") and isinstance(value, (int, float)):
            raw = value / self.scale if self.scale else value
            return int(round(raw)) if self.kind == "integer" else raw
        return value


class SinumDevice:
    """Convenience wrapper over one device object returned by the API."""

    def __init__(self, data: dict[str, Any], catalog: Catalog) -> None:
        self.data = data
        self._catalog = catalog
        self._meta: dict[str, PropMeta] | None = None

    @staticmethod
    def make_key(device_class: str, device_id: int) -> str:
        return f"{device_class}:{device_id}"

    @property
    def key(self) -> str:
        return self.make_key(self.device_class, self.id)

    @property
    def id(self) -> int:
        return int(self.data["id"])

    @property
    def device_class(self) -> str:
        return str(self.data.get("class", ""))

    @property
    def type(self) -> str:
        return str(self.data.get("type", ""))

    @property
    def variant(self) -> str:
        return str(self.data.get("variant") or "generic")

    @property
    def name(self) -> str:
        return str(self.data.get("name") or f"{self.type} {self.id}")

    @property
    def purpose(self) -> str:
        return str(self.data.get("purpose") or "general")

    @property
    def labels(self) -> list[str]:
        return list(self.data.get("labels") or [])

    @property
    def room_id(self) -> int | None:
        return self.data.get("room_id")

    @property
    def parent_id(self) -> int | None:
        return self.data.get("parent_id")

    @property
    def available(self) -> bool:
        return self.data.get("status", "online") in STATUS_AVAILABLE

    @property
    def visible(self) -> bool:
        return self.data.get("visible", True) is not False

    @property
    def commands(self) -> dict[str, str]:
        return self._catalog.commands(self.device_class, self.type)

    def has_command(self, command: str) -> bool:
        return command in self.commands

    @property
    def meta(self) -> dict[str, PropMeta]:
        if self._meta is None:
            props = self._catalog.props(self.device_class, self.type, self.variant)
            self._meta = {k: PropMeta.from_catalog(k, v) for k, v in props.items()}
        return self._meta

    def prop(self, key: str) -> PropMeta | None:
        if "." in key:
            parent, child = key.split(".", 1)
            pmeta = self.meta.get(parent)
            return pmeta.children.get(child) if pmeta else None
        if key in self.meta:
            return self.meta[key]
        return PropMeta.guess(key, self.data.get(key))

    def raw(self, key: str) -> Any:
        if "." in key:
            parent, child = key.split(".", 1)
            obj = self.data.get(parent)
            return obj.get(child) if isinstance(obj, dict) else None
        return self.data.get(key)

    def has(self, key: str) -> bool:
        if "." in key:
            parent, child = key.split(".", 1)
            obj = self.data.get(parent)
            return isinstance(obj, dict) and child in obj
        return key in self.data

    def value(self, key: str) -> Any:
        meta = self.prop(key)
        raw = self.raw(key)
        return meta.to_value(raw) if meta else raw

    def temperature(self, key: str) -> float | None:
        """Temperatures are sent as integers multiplied by 10."""
        raw = self.raw(key)
        if raw is None or isinstance(raw, bool):
            return None
        meta = self.prop(key)
        scale = meta.scale if meta and meta.scale != 1.0 else 0.1
        return round(raw * scale, 2)

    def temperature_raw(self, key: str, value: float) -> int:
        meta = self.prop(key)
        scale = meta.scale if meta and meta.scale != 1.0 else 0.1
        return int(round(value / scale))
