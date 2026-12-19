"""The Sinum (TECH Sterowniki) integration."""
from __future__ import annotations

import logging

import voluptuous as vol
from homeassistant.const import CONF_HOST, CONF_TOKEN, Platform
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .api import SinumClient
from .const import (
    ATTR_BODY,
    ATTR_COMMAND,
    ATTR_PROPERTY,
    ATTR_VALUE,
    CONF_CREATE_CONFIG_ENTITIES,
    DEFAULT_CREATE_CONFIG_ENTITIES,
    DOMAIN,
    MANUFACTURER,
    SERVICE_SEND_COMMAND,
    SERVICE_SET_PROPERTY,
)
from .coordinator import SinumConfigEntry, SinumCoordinator
from .entity import HUB_CHILD_CLASSES, device_identifier, hub_identifier, parent_identifier
from .mapping import plan_entities
from .model import Catalog

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.ALARM_CONTROL_PANEL,
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.CAMERA,
    Platform.CLIMATE,
    Platform.COVER,
    Platform.EVENT,
    Platform.LIGHT,
    Platform.LOCK,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

SEND_COMMAND_SCHEMA = vol.Schema(
    {
        vol.Required("device_id"): cv.string,
        vol.Required(ATTR_COMMAND): cv.string,
        vol.Optional(ATTR_BODY): object,
    }
)
SET_PROPERTY_SCHEMA = vol.Schema(
    {
        vol.Required("device_id"): cv.string,
        vol.Required(ATTR_PROPERTY): cv.string,
        vol.Required(ATTR_VALUE): object,
    }
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register services shared by all central units."""

    def _resolve(call: ServiceCall):
        dev_reg = dr.async_get(hass)
        entry = dev_reg.async_get(call.data["device_id"])
        if entry is None:
            raise ServiceValidationError("Unknown device")
        for config_entry_id in entry.config_entries:
            config_entry = hass.config_entries.async_get_entry(config_entry_id)
            if not config_entry or config_entry.domain != DOMAIN or not hasattr(config_entry, "runtime_data"):
                continue
            coordinator: SinumCoordinator = config_entry.runtime_data
            for domain, ident in entry.identifiers:
                if domain != DOMAIN:
                    continue
                key = ident.removeprefix(f"{coordinator.data.uid}_")
                if key in coordinator.data.devices:
                    return coordinator, coordinator.data.devices[key]
        raise ServiceValidationError("This device is not a Sinum device (choose a device, not the central unit)")

    async def send_command(call: ServiceCall) -> ServiceResponse:
        coordinator, device = _resolve(call)
        command = call.data[ATTR_COMMAND]
        if device.commands and command not in device.commands:
            raise ServiceValidationError(
                f"'{command}' is not a known command for {device.type}. "
                f"Known: {', '.join(sorted(device.commands))}"
            )
        await coordinator.async_command(device, command, call.data.get(ATTR_BODY))
        return {"device": device.key, "state": coordinator.data.devices[device.key].data}

    async def set_property(call: ServiceCall) -> ServiceResponse:
        coordinator, device = _resolve(call)
        prop = call.data[ATTR_PROPERTY]
        meta = device.prop(prop)
        if meta and meta.read_only:
            raise ServiceValidationError(f"'{prop}' is read-only")
        value = call.data[ATTR_VALUE]
        raw = meta.to_raw(value) if meta else value
        await coordinator.async_patch(device, {prop: raw})
        return {"device": device.key, "state": coordinator.data.devices[device.key].data}

    hass.services.async_register(
        DOMAIN, SERVICE_SEND_COMMAND, send_command, schema=SEND_COMMAND_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN, SERVICE_SET_PROPERTY, set_property, schema=SET_PROPERTY_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: SinumConfigEntry) -> bool:
    """Set up a Sinum central unit."""
    catalog = await hass.async_add_executor_job(Catalog.load)
    client = SinumClient(entry.data[CONF_HOST], entry.data[CONF_TOKEN], async_get_clientsession(hass))
    coordinator = SinumCoordinator(hass, entry, client, catalog)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    _register_devices(hass, entry, coordinator)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _remove_stale(hass, entry, coordinator)
    coordinator.async_start_websocket()
    entry.async_on_unload(entry.add_update_listener(_async_reload))

    # Devices or scenes added on the central unit -> reload to create their entities.
    known = (set(coordinator.data.devices), set(coordinator.data.scenes))

    @callback
    def _check_new_devices() -> None:
        current = (set(coordinator.data.devices), set(coordinator.data.scenes))
        if current[0] - known[0] or current[1] - known[1]:
            _LOGGER.info("New Sinum devices or scenes found, reloading the integration")
            hass.config_entries.async_schedule_reload(entry.entry_id)

    entry.async_on_unload(coordinator.async_add_listener(_check_new_devices))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SinumConfigEntry) -> bool:
    await entry.runtime_data.async_stop_websocket()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_reload(hass: HomeAssistant, entry: SinumConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


def _register_devices(hass: HomeAssistant, entry: SinumConfigEntry, coordinator: SinumCoordinator) -> None:
    """Central unit and physical modules, so logical devices can link to them."""
    dev_reg = dr.async_get(hass)
    info = coordinator.data.info
    dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={hub_identifier(coordinator)},
        manufacturer=MANUFACTURER,
        name=entry.title,
        model=str(info.get("device_type", "Sinum")).replace("_", " ").title(),
        sw_version=info.get("version"),
        configuration_url=coordinator.client.base_url,
    )
    for key, parent in coordinator.data.parents.items():
        if key.split(":", 1)[0] in HUB_CHILD_CLASSES:
            continue
        dev_reg.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={parent_identifier(coordinator, key)},
            manufacturer=parent.get("firm") or MANUFACTURER,
            name=parent.get("name") or parent.get("model") or key,
            model=parent.get("model"),
            sw_version=parent.get("version"),
            via_device=hub_identifier(coordinator),
        )


def _remove_stale(hass: HomeAssistant, entry: SinumConfigEntry, coordinator: SinumCoordinator) -> None:
    """Drop entities and devices this version no longer creates (or that were deleted on the hub)."""
    config = entry.options.get(CONF_CREATE_CONFIG_ENTITIES, DEFAULT_CREATE_CONFIG_ENTITIES)
    uid = coordinator.data.uid
    expected = {f"{uid}_scene_{scene_id}" for scene_id in coordinator.data.scenes}
    devices = {hub_identifier(coordinator)}
    for key in coordinator.data.parents:
        if key.split(":", 1)[0] not in HUB_CHILD_CLASSES:
            devices.add(parent_identifier(coordinator, key))
    for key, device in coordinator.data.devices.items():
        devices.add(device_identifier(coordinator, key))
        for plan in plan_entities(device, config_entities=config):
            expected.add(f"{uid}_{key}" if plan.key == "_primary" else f"{uid}_{key}_{plan.key}")

    ent_reg = er.async_get(hass)
    for ent in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
        if ent.unique_id not in expected:
            _LOGGER.debug("Removing stale entity %s", ent.entity_id)
            ent_reg.async_remove(ent.entity_id)

    dev_reg = dr.async_get(hass)
    for dev in dr.async_entries_for_config_entry(dev_reg, entry.entry_id):
        if not dev.identifiers & devices:
            _LOGGER.debug("Removing stale device %s", dev.name)
            dev_reg.async_update_device(dev.id, remove_config_entry_id=entry.entry_id)


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: SinumConfigEntry, device_entry: dr.DeviceEntry
) -> bool:
    """Allow removing devices that no longer exist on the central unit."""
    coordinator = entry.runtime_data
    for domain, ident in device_entry.identifiers:
        if domain != DOMAIN:
            continue
        key = ident.removeprefix(f"{coordinator.data.uid}_")
        if key in coordinator.data.devices:
            return False
        if key.startswith("parent_") and key.removeprefix("parent_") in coordinator.data.parents:
            return False
        if ident == coordinator.data.uid:
            return False
    return True
