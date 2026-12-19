"""Config flow for Sinum."""
from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_HOST, CONF_TOKEN
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import SinumAuthError, SinumClient, SinumConnectionError, SinumError
from .const import (
    CONF_CREATE_CONFIG_ENTITIES,
    CONF_IMPORT_SATEL,
    CONF_SCAN_INTERVAL,
    CONF_USE_WEBSOCKET,
    DEFAULT_CREATE_CONFIG_ENTITIES,
    DEFAULT_IMPORT_SATEL,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_USE_WEBSOCKET,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)

USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): TextSelector(),
        vol.Required(CONF_TOKEN): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
    }
)


async def _validate(hass, host: str, token: str) -> dict[str, Any]:
    client = SinumClient(host, token, async_get_clientsession(hass))
    info = await client.get_info()
    await client.get_devices()  # proves the token is accepted for device access
    return info if isinstance(info, dict) else {}


class SinumConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Sinum."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            try:
                info = await _validate(self.hass, host, user_input[CONF_TOKEN])
            except SinumAuthError:
                errors["base"] = "invalid_auth"
            except SinumConnectionError:
                errors["base"] = "cannot_connect"
            except SinumError:
                _LOGGER.exception("Unexpected Sinum API error")
                errors["base"] = "unknown"
            else:
                uid = str(info.get("uid") or info.get("tdfp_uuid") or host)
                await self.async_set_unique_id(uid)
                self._abort_if_unique_id_configured(updates={CONF_HOST: host})
                title = info.get("name") or "Sinum"
                if title == "sinum":
                    title = "Sinum"
                return self.async_create_entry(
                    title=title,
                    data={CONF_HOST: host, CONF_TOKEN: user_input[CONF_TOKEN].strip()},
                )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input or {}),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            try:
                await _validate(self.hass, entry.data[CONF_HOST], user_input[CONF_TOKEN])
            except SinumAuthError:
                errors["base"] = "invalid_auth"
            except SinumConnectionError:
                errors["base"] = "cannot_connect"
            else:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_TOKEN: user_input[CONF_TOKEN].strip()}
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {vol.Required(CONF_TOKEN): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))}
            ),
            errors=errors,
        )

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        entry = self._get_reconfigure_entry()
        if user_input is not None:
            try:
                info = await _validate(self.hass, user_input[CONF_HOST], user_input[CONF_TOKEN])
            except SinumAuthError:
                errors["base"] = "invalid_auth"
            except SinumConnectionError:
                errors["base"] = "cannot_connect"
            else:
                uid = str(info.get("uid") or info.get("tdfp_uuid") or user_input[CONF_HOST])
                await self.async_set_unique_id(uid)
                self._abort_if_unique_id_mismatch()
                return self.async_update_reload_and_abort(entry, data_updates=user_input)
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input or dict(entry.data)),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> SinumOptionsFlow:
        return SinumOptionsFlow()


class SinumOptionsFlow(OptionsFlow):
    """Polling interval, WebSocket and configuration entities."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        options = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_SCAN_INTERVAL, default=options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL, step=1,
                        unit_of_measurement="s", mode=NumberSelectorMode.BOX,
                    )
                ),
                vol.Required(
                    CONF_USE_WEBSOCKET, default=options.get(CONF_USE_WEBSOCKET, DEFAULT_USE_WEBSOCKET)
                ): bool,
                vol.Required(
                    CONF_CREATE_CONFIG_ENTITIES,
                    default=options.get(CONF_CREATE_CONFIG_ENTITIES, DEFAULT_CREATE_CONFIG_ENTITIES),
                ): bool,
                vol.Required(
                    CONF_IMPORT_SATEL, default=options.get(CONF_IMPORT_SATEL, DEFAULT_IMPORT_SATEL)
                ): bool,
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
