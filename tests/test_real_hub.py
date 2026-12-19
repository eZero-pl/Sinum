"""Tests against data captured from a real central unit (showroom, API 1.25.1)."""
from __future__ import annotations

import asyncio
import json
from unittest.mock import AsyncMock, patch

from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sinum.api import SinumAuthError, SinumClient, frame_types
from custom_components.sinum.const import CONF_IMPORT_SATEL, CONF_USE_WEBSOCKET, DOMAIN

from .conftest import BASE, FIXTURES, HOST, TOKEN

UID = "0xreal-uid"


def _hub() -> dict:
    return json.loads((FIXTURES / "hub_showroom.json").read_text(encoding="utf-8"))


def _mock(aioclient_mock, hub: dict) -> None:
    aioclient_mock.get(f"{BASE}/info", json=hub["info"])
    aioclient_mock.get(f"{BASE}/devices", json={"data": hub["devices"]})
    aioclient_mock.get(f"{BASE}/parent-devices", json={"data": hub["parents"]})
    aioclient_mock.get(f"{BASE}/rooms", json={"data": hub["rooms"]})
    aioclient_mock.get(f"{BASE}/scenes", json={"data": hub["scenes"]})


def _entry(**options) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN, title="Sinum", unique_id=UID, data={"host": HOST, "token": TOKEN},
        options={CONF_USE_WEBSOCKET: False, **options},
    )


async def _setup(hass, aioclient_mock, entry=None):
    _mock(aioclient_mock, _hub())
    entry = entry or _entry()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _eid(hass, platform: str, unique_id: str) -> str | None:
    return er.async_get(hass).async_get_entity_id(platform, DOMAIN, unique_id)


async def test_showroom_entities(hass, aioclient_mock):
    await _setup(hass, aioclient_mock)
    # relays with purpose "light" are lights
    assert _eid(hass, "light", f"{UID}_wtp:2")
    assert hass.states.get(_eid(hass, "light", f"{UID}_wtp:2")).state == "on"
    # the virtual thermostat is the climate entity ...
    climate = hass.states.get(_eid(hass, "climate", f"{UID}_virtual:1"))
    assert climate.attributes["temperature"] == 21.5
    assert climate.attributes["current_temperature"] == 22.8
    assert climate.attributes["current_humidity"] == 35
    # ... the regulator it manages is not duplicated
    assert _eid(hass, "climate", f"{UID}_wtp:5") is None
    # light sensor main reading
    lux = hass.states.get(_eid(hass, "sensor", f"{UID}_wtp:14_illuminance"))
    assert lux.state == "25" and lux.attributes["unit_of_measurement"] == "lx"
    # Satel devices are skipped by default (Home Assistant has its own Satel integration)
    assert _eid(hass, "alarm_control_panel", f"{UID}_alarm_system:8") is None
    assert _eid(hass, "binary_sensor", f"{UID}_alarm_system:1_state") is None
    # Lua scenes
    assert _eid(hass, "button", f"{UID}_scene_1")


async def test_showroom_devices(hass, aioclient_mock):
    await _setup(hass, aioclient_mock)
    dev_reg = dr.async_get(hass)
    hub = dev_reg.async_get_device(identifiers={(DOMAIN, UID)})
    switch = dev_reg.async_get_device(identifiers={(DOMAIN, f"{UID}_parent_wtp:2")})
    assert switch.model == "WS-03"
    relay = dev_reg.async_get_device(identifiers={(DOMAIN, f"{UID}_wtp:2")})
    assert relay.via_device_id == switch.id
    assert relay.model.startswith("WS-03")
    assert dev_reg.async_get_device(identifiers={(DOMAIN, f"{UID}_parent_alarm_system:1")}) is None
    # transceivers built into the central unit: one device each, directly under the hub
    assert dev_reg.async_get_device(identifiers={(DOMAIN, f"{UID}_parent_system_module:1")}) is None
    wtp_tr = dev_reg.async_get_device(identifiers={(DOMAIN, f"{UID}_system_module:1")})
    assert wtp_tr.name == "WTP Transceiver"
    assert wtp_tr.via_device_id == hub.id
    assert "S-F730" in wtp_tr.model
    ent = er.async_get(hass).async_get(_eid(hass, "sensor", f"{UID}_system_module:1_link_latency"))
    assert ent.entity_category == "diagnostic" and ent.disabled_by is not None


async def test_stale_entities_are_removed(hass, aioclient_mock):
    entry = _entry()
    entry.add_to_hass(hass)
    ent_reg = er.async_get(hass)
    stale = ent_reg.async_get_or_create("climate", DOMAIN, f"{UID}_wtp:5", config_entry=entry)
    dev_reg = dr.async_get(hass)
    old = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, f"{UID}_parent_system_module:1")}, name="S-F730 MCU FW"
    )
    await _setup(hass, aioclient_mock, entry)
    assert ent_reg.async_get(stale.entity_id) is None
    assert dev_reg.async_get(old.id) is None


async def test_light_relay_turn_off(hass, aioclient_mock):
    await _setup(hass, aioclient_mock)
    url = f"{BASE}/devices/wtp/2/command/turn_off"
    aioclient_mock.post(url, json={})
    await hass.services.async_call(
        "light", "turn_off", {ATTR_ENTITY_ID: _eid(hass, "light", f"{UID}_wtp:2")}, blocking=True
    )
    assert any(str(c[1]) == url for c in aioclient_mock.mock_calls)


def test_frame_types():
    frame = [{"data": {"details": "", "payload": {}, "type": "unauthorized"}}]
    assert frame_types(frame) == {"unauthorized"}
    assert frame_types({"data": {"type": "device_updated"}}) == {"device_updated"}
    assert frame_types("text") == set()


def test_ws_auth_variants():
    client = SinumClient(HOST, TOKEN, session=None)  # type: ignore[arg-type]
    url, kwargs = client._ws_connect_args("header")
    assert url.endswith("/api/v1/ws") and kwargs["headers"]["Authorization"] == TOKEN
    assert client._ws_connect_args("bearer")[1]["headers"]["Authorization"] == f"Bearer {TOKEN}"
    assert client._ws_connect_args("query_token")[0].endswith(f"/ws?token={TOKEN}")


async def test_ws_falls_back_to_polling(hass, aioclient_mock):
    entry = _entry(**{CONF_USE_WEBSOCKET: True})
    with patch.object(SinumClient, "listen", AsyncMock(side_effect=SinumAuthError("unauthorized"))) as listen:
        await _setup(hass, aioclient_mock, entry)
        for _ in range(20):
            await asyncio.sleep(0)
        await hass.async_block_till_done()
    coordinator = entry.runtime_data
    assert listen.await_count == len(SinumClient.WS_AUTH_MODES)
    assert coordinator.ws_auth_mode == "unsupported"
    assert coordinator.ws_auth_rejected == list(SinumClient.WS_AUTH_MODES)


async def test_ws_remembers_working_mode(hass, aioclient_mock):
    entry = _entry(**{CONF_USE_WEBSOCKET: True})
    started = asyncio.Event()

    async def fake_listen(on_message, on_connect=None, *, auth_mode="header"):
        if auth_mode in ("query_access_token", "header"):
            raise SinumAuthError("unauthorized")
        on_connect()
        started.set()
        await asyncio.Event().wait()  # stay connected

    with patch.object(SinumClient, "listen", side_effect=fake_listen):
        await _setup(hass, aioclient_mock, entry)
        await asyncio.wait_for(started.wait(), 2)
    assert entry.runtime_data.ws_auth_mode == "bearer"
    assert entry.runtime_data.ws_connected
    await hass.config_entries.async_unload(entry.entry_id)


def test_ws_url_uses_access_token():
    client = SinumClient(HOST, TOKEN, session=None)  # type: ignore[arg-type]
    assert SinumClient.WS_AUTH_MODES[0] == "query_access_token"
    assert client._ws_connect_args("query_access_token")[0] == f"ws://{HOST}/api/v1/ws?access_token={TOKEN}"


async def test_ws_events_from_real_hub(hass, aioclient_mock):
    """Frames captured from the Sinum web panel."""
    await _setup(hass, aioclient_mock)
    coordinator = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    requests_before = len(aioclient_mock.mock_calls)
    frames = [
        [{"data": {"details": "update_state", "payload": {"update_state": "idle"}, "type": "update"}}],
        [{"data": {"details": "minutes", "payload": {"time": "2026-12-19T17:41:01+02:00"}, "type": "minute_changed"}}],
        [{"data": {"details": "temperature", "payload": {"class": "wtp", "id": 12, "temperature": 197},
                   "type": "device_state_changed"}}],
        [{"data": {"details": "link_latency", "payload": {"class": "system_module", "id": 3, "link_latency": 1},
                   "type": "device_state_changed"}}],
        [{"data": {"details": "state", "payload": {"class": "wtp", "id": 2, "state": False},
                   "type": "device_state_changed"}}],
    ]
    for frame in frames:
        await coordinator._on_ws_message(frame)
    await hass.async_block_till_done()
    assert hass.states.get(_eid(hass, "sensor", f"{UID}_wtp:12_temperature")).state == "19.7"
    assert hass.states.get(_eid(hass, "light", f"{UID}_wtp:2")).state == "off"
    # state changes are applied locally, without asking the central unit
    assert len(aioclient_mock.mock_calls) == requests_before
    # housekeeping frames are not kept as diagnostics samples
    assert len(coordinator.ws_samples) == 3


async def test_ws_unknown_device_triggers_refresh(hass, aioclient_mock):
    await _setup(hass, aioclient_mock)
    coordinator = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    with patch.object(coordinator, "async_request_refresh", AsyncMock()) as refresh:
        await coordinator._on_ws_message(
            [{"data": {"details": "state", "payload": {"class": "wtp", "id": 77, "state": True},
                       "type": "device_state_changed"}}]
        )
        await coordinator._on_ws_message(
            [{"data": {"details": "", "payload": {"city_name": "Wołomin"}, "type": "weather_changed"}}]
        )
    assert refresh.await_count == 1


async def test_satel_import_option(hass, aioclient_mock):
    await _setup(hass, aioclient_mock, _entry(**{CONF_IMPORT_SATEL: True}))
    assert hass.states.get(_eid(hass, "alarm_control_panel", f"{UID}_alarm_system:8")).state == "disarmed"
    satel = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, f"{UID}_parent_alarm_system:1")})
    assert satel.manufacturer == "Satel" and satel.model == "INTEGRA-128"


async def test_satel_ws_events_do_not_refresh(hass, aioclient_mock):
    await _setup(hass, aioclient_mock)
    coordinator = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    with patch.object(coordinator, "async_request_refresh", AsyncMock()) as refresh:
        await coordinator._on_ws_message(
            [{"data": {"details": "state", "payload": {"class": "alarm_system", "id": 1, "state": True},
                       "type": "device_state_changed"}}]
        )
    refresh.assert_not_awaited()


async def test_existing_satel_entities_removed_when_disabled(hass, aioclient_mock):
    entry = _entry()
    entry.add_to_hass(hass)
    ent_reg = er.async_get(hass)
    old = ent_reg.async_get_or_create("alarm_control_panel", DOMAIN, f"{UID}_alarm_system:8", config_entry=entry)
    await _setup(hass, aioclient_mock, entry)
    assert ent_reg.async_get(old.entity_id) is None
