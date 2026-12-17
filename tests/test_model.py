"""Unit tests for the catalog, value conversion and entity planning."""
from __future__ import annotations

import pytest

from custom_components.sinum.event import parse_action
from custom_components.sinum.mapping import humanize, plan_entities
from custom_components.sinum.model import Catalog, SinumDevice

from .conftest import load_examples


@pytest.fixture(scope="module")
def catalog() -> Catalog:
    return Catalog.load()


def test_every_example_type_is_in_catalog(catalog):
    for schema, example in load_examples().items():
        assert catalog.is_known(example["class"], example["type"]), schema
        assert catalog.props(example["class"], example["type"], example.get("variant")), schema


def test_every_example_plans_without_error(catalog):
    for example in load_examples().values():
        device = SinumDevice(example, catalog)
        for plan in plan_entities(device):
            if plan.key != "_primary":
                assert device.has(plan.key)
                device.value(plan.key)


def test_scaling_round_trip(catalog):
    device = SinumDevice(load_examples()["Device.VIRTUAL.Thermostat"], catalog)
    meta = device.prop("target_temperature")
    assert meta.scale == pytest.approx(0.1)
    assert meta.to_raw(21.5) == 215
    assert device.temperature("target_temperature") == pytest.approx(device.raw("target_temperature") / 10)


def test_unknown_variant_falls_back(catalog):
    props = catalog.props("virtual", "gate", "garage_gate")
    assert "state" in props


def test_nested_properties(catalog):
    example = load_examples()["Device.Modbus.SolarEdgeSingleInverter"]
    device = SinumDevice(example, catalog)
    keys = {p.key for p in plan_entities(device)}
    assert any(k.startswith("pv.") for k in keys)


def test_humanize():
    assert humanize("energy_consumed_today") == "Energy consumed today"
    assert humanize("pv.power") == "PV power"
    assert humanize("co2") == "CO₂"


def test_parse_action():
    assert parse_action("button_1_clicked_10_times") == (
        "clicked", {"action": "button_1_clicked_10_times", "button": 1, "clicks": 10}
    )
    assert parse_action("button_2_held_2_seconds")[1]["seconds"] == 2
    assert parse_action("weird")[0] == "other"
