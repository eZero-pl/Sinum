"""Fixtures: a fake Sinum central unit built from the OpenAPI examples."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sinum.const import CONF_IMPORT_SATEL, CONF_USE_WEBSOCKET, DOMAIN

HOST = "192.168.1.50"
BASE = f"http://{HOST}/api/v1"
TOKEN = "2e9dd4eb18a2d5f54c5143f1"
FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


def load_examples() -> dict[str, dict]:
    return json.loads((FIXTURES / "spec_examples.json").read_text(encoding="utf-8"))


def build_hub() -> dict:
    """Devices grouped by class with unique ids, plus rooms, scenes, parents."""
    devices: dict[str, list] = {}
    by_schema: dict[str, dict] = {}
    next_id: dict[str, int] = {}
    for schema, example in sorted(load_examples().items()):
        dev = copy.deepcopy(example)
        cls = dev["class"]
        next_id[cls] = next_id.get(cls, 0) + 1
        dev["id"] = next_id[cls]
        dev["status"] = "online"
        dev["room_id"] = 1
        dev["parent_id"] = 1 if cls in ("wtp", "sbus") else None
        devices.setdefault(cls, []).append(dev)
        by_schema[schema] = dev
    info = {
        "api": "1.25", "name": "sinum", "uid": "0xtest-uid", "version": "1.25.1",
        "device_type": "sinum_pro", "ip": HOST, "locale": {"region": "eu"},
    }
    parents = {
        "wtp": [{"id": 1, "name": "R-S3", "model": "R-S3", "version": "1.0.0", "firm": "Tech", "devices": []}],
        "sbus": [{"id": 1, "name": "PS-08m", "model": "PS-08m", "version": "2.0.0", "firm": "Tech", "devices": []}],
    }
    rooms = [{"id": 1, "name": "Salon"}]
    scenes = [{"id": 7, "name": "Wyjście z domu", "enabled": True}]
    return {"devices": devices, "by_schema": by_schema, "info": info, "parents": parents,
            "rooms": rooms, "scenes": scenes}


@pytest.fixture
def hub() -> dict:
    return build_hub()


@pytest.fixture
def mock_hub(aioclient_mock, hub):
    aioclient_mock.get(f"{BASE}/info", json=hub["info"])
    aioclient_mock.get(f"{BASE}/devices", json={"data": hub["devices"]})
    aioclient_mock.get(f"{BASE}/parent-devices", json={"data": hub["parents"]})
    aioclient_mock.get(f"{BASE}/rooms", json={"data": hub["rooms"]})
    aioclient_mock.get(f"{BASE}/scenes", json={"data": hub["scenes"]})
    return aioclient_mock


@pytest.fixture
def config_entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="Sinum",
        unique_id="0xtest-uid",
        data={"host": HOST, "token": TOKEN},
        options={CONF_USE_WEBSOCKET: False, CONF_IMPORT_SATEL: True},
    )
