"""End-to-end tests against a fake central unit with every documented device type."""
from __future__ import annotations

from collections import Counter

import pytest
from homeassistant.const import ATTR_ENTITY_ID, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.sinum.const import DOMAIN

from .conftest import BASE


async def _setup(hass: HomeAssistant, config_entry) -> None:
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()


def _entity_for(hass: HomeAssistant, unique_id: str, platform: str) -> str:
    entity_id = er.async_get(hass).async_get_entity_id(platform, DOMAIN, unique_id)
    assert entity_id, f"no {platform} entity with unique_id {unique_id}"
    return entity_id


def _uid(hub: dict, schema: str, key: str | None = None) -> str:
    dev = hub["by_schema"][schema]
    base = f"0xtest-uid_{dev['class']}:{dev['id']}"
    return base if key is None else f"{base}_{key}"


async def test_setup_creates_entities_for_all_examples(hass, mock_hub, config_entry, hub, caplog):
    await _setup(hass, config_entry)
    ent_reg = er.async_get(hass)
    entries = er.async_entries_for_config_entry(ent_reg, config_entry.entry_id)
    platforms = Counter(e.domain for e in entries)
    for platform in ("sensor", "binary_sensor", "switch", "light", "cover", "climate", "lock",
                     "event", "alarm_control_panel", "select", "number", "button"):
        assert platforms[platform] > 0, f"no {platform} entities"
    assert len(entries) > 1500
    # no entity crashed while writing its state
    assert "Error adding entit" not in caplog.text
    assert "Traceback" not in caplog.text
    # every enabled entity has a state
    for entry in entries:
        if entry.disabled_by is None:
            assert hass.states.get(entry.entity_id) is not None, entry.entity_id

    dev_reg = dr.async_get(hass)
    hub_dev = dev_reg.async_get_device(identifiers={(DOMAIN, "0xtest-uid")})
    assert hub_dev and hub_dev.model == "Sinum Pro"
    parent = dev_reg.async_get_device(identifiers={(DOMAIN, "0xtest-uid_parent_wtp:1")})
    assert parent and parent.model == "R-S3"


async def test_sensor_values_are_scaled(hass, mock_hub, config_entry, hub):
    await _setup(hass, config_entry)
    temp = hass.states.get(_entity_for(hass, _uid(hub, "Device.WTP.TemperatureSensor", "temperature"), "sensor"))
    raw = hub["by_schema"]["Device.WTP.TemperatureSensor"]["temperature"]
    assert float(temp.state) == pytest.approx(raw / 10)
    assert temp.attributes["unit_of_measurement"] == "°C"
    assert temp.attributes["device_class"] == "temperature"

    meter = hub["by_schema"]["Device.WTP.EnergyMeter"]
    energy = hass.states.get(_entity_for(hass, _uid(hub, "Device.WTP.EnergyMeter", "energy_consumed_total"), "sensor"))
    assert float(energy.state) == pytest.approx(meter["energy_consumed_total"] / 1000)
    assert energy.attributes["unit_of_measurement"] == "kWh"
    assert energy.attributes["state_class"] == "total_increasing"

    power = hass.states.get(_entity_for(hass, _uid(hub, "Device.WTP.EnergyMeter", "active_power"), "sensor"))
    assert float(power.state) == pytest.approx(meter["active_power"] / 1000)


async def test_climate_thermostat(hass, mock_hub, config_entry, hub):
    await _setup(hass, config_entry)
    dev = hub["by_schema"]["Device.VIRTUAL.Thermostat"]
    entity_id = _entity_for(hass, _uid(hub, "Device.VIRTUAL.Thermostat"), "climate")
    state = hass.states.get(entity_id)
    assert state.state == "heat"
    assert state.attributes["temperature"] == pytest.approx(dev["target_temperature"] / 10)
    assert state.attributes["current_temperature"] == pytest.approx(dev["temperature"] / 10)
    assert state.attributes["preset_mode"] == "manual"

    url = f"{BASE}/devices/virtual/{dev['id']}/command/set_target_temperature"
    mock_hub.post(url, json={})
    await hass.services.async_call("climate", "set_temperature", {ATTR_ENTITY_ID: entity_id, "temperature": 21.5},
                                   blocking=True)
    call = next(c for c in mock_hub.mock_calls if str(c[1]) == url)
    assert call[2] == {"set_target_temperature": 215}

    url = f"{BASE}/devices/virtual/{dev['id']}/command/set_mode"
    mock_hub.post(url, json={})
    await hass.services.async_call("climate", "set_hvac_mode", {ATTR_ENTITY_ID: entity_id, "hvac_mode": "off"},
                                   blocking=True)
    call = next(c for c in mock_hub.mock_calls if str(c[1]) == url)
    assert call[2] == {"set_mode": "off"}


async def test_dimmer_light(hass, mock_hub, config_entry, hub):
    await _setup(hass, config_entry)
    dev = hub["by_schema"]["Device.WTP.Dimmer"]
    entity_id = _entity_for(hass, _uid(hub, "Device.WTP.Dimmer"), "light")
    url = f"{BASE}/devices/wtp/{dev['id']}/command/set_level"
    mock_hub.post(url, json={})
    await hass.services.async_call("light", "turn_on", {ATTR_ENTITY_ID: entity_id, "brightness_pct": 40},
                                   blocking=True)
    call = next(c for c in mock_hub.mock_calls if str(c[1]) == url)
    assert call[2] == {"set_level": [40, 5]}


async def test_rgb_light_color(hass, mock_hub, config_entry, hub):
    await _setup(hass, config_entry)
    dev = hub["by_schema"]["Device.WTP.RGBController"]
    entity_id = _entity_for(hass, _uid(hub, "Device.WTP.RGBController"), "light")
    for cmd in ("turn_on", "set_color"):
        mock_hub.post(f"{BASE}/devices/wtp/{dev['id']}/command/{cmd}", json={})
    await hass.services.async_call("light", "turn_on", {ATTR_ENTITY_ID: entity_id, "rgb_color": [255, 0, 16]},
                                   blocking=True)
    urls = [str(c[1]) for c in mock_hub.mock_calls if c[0] == "POST"]
    assert urls[-2].endswith("/command/turn_on")
    assert urls[-1].endswith("/command/set_color")
    assert mock_hub.mock_calls[-1][2] == {"set_color": ["#ff0010", 5]}


async def test_cover_position(hass, mock_hub, config_entry, hub):
    await _setup(hass, config_entry)
    dev = hub["by_schema"]["Device.WTP.BlindController"]
    entity_id = _entity_for(hass, _uid(hub, "Device.WTP.BlindController"), "cover")
    state = hass.states.get(entity_id)
    assert state.attributes["current_position"] == dev["current_opening"]
    url = f"{BASE}/devices/wtp/{dev['id']}/command/open"
    mock_hub.post(url, json={})
    await hass.services.async_call("cover", "set_cover_position", {ATTR_ENTITY_ID: entity_id, "position": 55},
                                   blocking=True)
    assert next(c for c in mock_hub.mock_calls if str(c[1]) == url)[2] == {"open": 55}


async def test_relay_switch_and_command_response(hass, mock_hub, config_entry, hub):
    await _setup(hass, config_entry)
    dev = hub["by_schema"]["Device.SBus.Relay"]
    entity_id = _entity_for(hass, _uid(hub, "Device.SBus.Relay"), "switch")
    updated = {**dev, "state": True}
    mock_hub.post(f"{BASE}/devices/sbus/{dev['id']}/command/turn_on", json={"data": updated})
    await hass.services.async_call("switch", "turn_on", {ATTR_ENTITY_ID: entity_id}, blocking=True)
    # the device object returned by the command is applied immediately
    assert hass.states.get(entity_id).state == "on"


async def test_number_patch_uses_raw_units(hass, mock_hub, config_entry, hub):
    await _setup(hass, config_entry)
    dev = hub["by_schema"]["Device.VIRTUAL.Thermostat"]
    unique_id = _uid(hub, "Device.VIRTUAL.Thermostat", "hysteresis")
    ent_reg = er.async_get(hass)
    entity_id = _entity_for(hass, unique_id, "number")
    ent_reg.async_update_entity(entity_id, disabled_by=None)
    await hass.config_entries.async_reload(next(iter(hass.config_entries.async_entries(DOMAIN))).entry_id)
    await hass.async_block_till_done()
    url = f"{BASE}/devices/virtual/{dev['id']}"
    mock_hub.patch(url, json={})
    await hass.services.async_call("number", "set_value", {ATTR_ENTITY_ID: entity_id, "value": 0.5}, blocking=True)
    assert next(c for c in mock_hub.mock_calls if str(c[1]) == url and c[0] == "PATCH")[2] == {"hysteresis": 5}


async def test_scene_button(hass, mock_hub, config_entry, hub):
    await _setup(hass, config_entry)
    entity_id = _entity_for(hass, "0xtest-uid_scene_7", "button")
    url = f"{BASE}/scenes/7/activate"
    mock_hub.post(url, json={})
    await hass.services.async_call("button", "press", {ATTR_ENTITY_ID: entity_id}, blocking=True)
    assert any(str(c[1]) == url for c in mock_hub.mock_calls)


async def test_send_command_service(hass, mock_hub, config_entry, hub):
    await _setup(hass, config_entry)
    dev = hub["by_schema"]["Device.VIRTUAL.Gate"]
    device = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, f"0xtest-uid_virtual:{dev['id']}")})
    url = f"{BASE}/devices/virtual/{dev['id']}/command/partial_open"
    mock_hub.post(url, json={})
    await hass.services.async_call(DOMAIN, "send_command", {"device_id": device.id, "command": "partial_open"},
                                   blocking=True)
    assert any(str(c[1]) == url for c in mock_hub.mock_calls)


async def test_offline_device_unavailable(hass, aioclient_mock, config_entry, hub):
    hub["by_schema"]["Device.WTP.FloodSensor"]["status"] = "offline"
    aioclient_mock.get(f"{BASE}/info", json=hub["info"])
    aioclient_mock.get(f"{BASE}/devices", json={"data": hub["devices"]})
    aioclient_mock.get(f"{BASE}/parent-devices", json={"data": hub["parents"]})
    aioclient_mock.get(f"{BASE}/rooms", json={"data": hub["rooms"]})
    aioclient_mock.get(f"{BASE}/scenes", json={"data": hub["scenes"]})
    await _setup(hass, config_entry)
    entity_id = _entity_for(hass, _uid(hub, "Device.WTP.FloodSensor", "flood_detected"), "binary_sensor")
    assert hass.states.get(entity_id).state == STATE_UNAVAILABLE


async def test_diagnostics_redacts(hass, mock_hub, config_entry):
    from custom_components.sinum.diagnostics import async_get_config_entry_diagnostics

    await _setup(hass, config_entry)
    diag = await async_get_config_entry_diagnostics(hass, config_entry)
    assert diag["entry"]["data"]["token"] == "**REDACTED**"
    assert diag["unknown_types"] == []
    assert len(diag["devices"]) == 208


async def test_new_device_triggers_reload(hass, mock_hub, config_entry, hub):
    import copy

    await _setup(hass, config_entry)
    new = copy.deepcopy(hub["by_schema"]["Device.SBus.Relay"])
    new["id"] = 999
    new["name"] = "Nowy przekaźnik"
    hub["devices"]["sbus"].append(new)
    mock_hub.clear_requests()
    for path, payload in (("info", hub["info"]), ("devices", {"data": hub["devices"]}),
                          ("parent-devices", {"data": hub["parents"]}), ("rooms", {"data": hub["rooms"]}),
                          ("scenes", {"data": hub["scenes"]})):
        mock_hub.get(f"{BASE}/{path}", json=payload)
    await config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert _entity_for(hass, "0xtest-uid_sbus:999", "switch")
