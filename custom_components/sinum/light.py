"""Lights: dimmers, RGB controllers, RGB integrators and relays used for lighting."""
from __future__ import annotations

from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_COLOR_TEMP_KELVIN,
    ATTR_RGB_COLOR,
    ATTR_TRANSITION,
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util.color import brightness_to_value, value_to_brightness

from .const import DEFAULT_TRANSITION_DS
from .coordinator import SinumConfigEntry, SinumCoordinator
from .entity import SinumEntity, entities_for
from .mapping import EntityPlan

PCT_RANGE = (1, 100)
MIN_KELVIN = 2000
MAX_KELVIN = 6500


async def async_setup_entry(
    hass: HomeAssistant, entry: SinumConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities(entities_for(entry.runtime_data, "light", SinumLight))


def _hex_to_rgb(value: Any) -> tuple[int, int, int] | None:
    if not isinstance(value, str) or not value.startswith("#") or len(value) != 7:
        return None
    try:
        return int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16)
    except ValueError:
        return None


class SinumLight(SinumEntity, LightEntity):
    """Light entity for several Sinum device types."""

    def __init__(self, coordinator: SinumCoordinator, device_key: str, plan: EntityPlan) -> None:
        super().__init__(coordinator, device_key, plan)
        self._attr_name = None
        dtype = self.device.type
        self._kind = dtype if dtype in ("dimmer", "rgb_controller", "dimmer_rgb_integrator") else "relay"
        if self._kind == "relay":
            self._attr_supported_color_modes = {ColorMode.ONOFF}
            self._attr_color_mode = ColorMode.ONOFF
        elif self._kind == "dimmer":
            self._attr_supported_color_modes = {ColorMode.BRIGHTNESS}
            self._attr_color_mode = ColorMode.BRIGHTNESS
            self._attr_supported_features = LightEntityFeature.TRANSITION
        else:
            modes = {ColorMode.RGB}
            if self.device.has("white_temperature") or self.device.has_command("set_temperature"):
                modes.add(ColorMode.COLOR_TEMP)
            self._attr_supported_color_modes = modes
            self._attr_min_color_temp_kelvin = MIN_KELVIN
            self._attr_max_color_temp_kelvin = MAX_KELVIN
            if self._kind == "rgb_controller":
                self._attr_supported_features = LightEntityFeature.TRANSITION

    # ----------------------------------------------------------- state
    @property
    def is_on(self) -> bool | None:
        state = self.device.raw("state")
        return state if isinstance(state, bool) else None

    @property
    def brightness(self) -> int | None:
        key = "target_level" if self._kind == "dimmer" else "brightness"
        level = self.device.raw(key)
        if not isinstance(level, (int, float)) or self._kind == "relay":
            return None
        return value_to_brightness(PCT_RANGE, max(level, 1))

    @property
    def color_mode(self) -> ColorMode:
        if self._kind in ("relay", "dimmer"):
            return self._attr_color_mode
        if self.device.raw("color_mode") == "temperature" and ColorMode.COLOR_TEMP in self._attr_supported_color_modes:
            return ColorMode.COLOR_TEMP
        return ColorMode.RGB

    @property
    def rgb_color(self) -> tuple[int, int, int] | None:
        return _hex_to_rgb(self.device.raw("led_color"))

    @property
    def color_temp_kelvin(self) -> int | None:
        value = self.device.raw("white_temperature")
        return int(value) if isinstance(value, (int, float)) else None

    # --------------------------------------------------------- control
    def _transition(self, kwargs: dict[str, Any]) -> int:
        """Transition in the unit the device expects."""
        seconds = kwargs.get(ATTR_TRANSITION)
        if self._kind == "dimmer_rgb_integrator":  # milliseconds
            return int((seconds if seconds is not None else DEFAULT_TRANSITION_DS / 10) * 1000)
        if seconds is None:
            return DEFAULT_TRANSITION_DS
        return max(1, min(6000, int(seconds * 10)))  # 0.1 s

    async def async_turn_on(self, **kwargs: Any) -> None:
        if self._kind == "relay":
            await self._command("turn_on") if self.device.has_command("turn_on") else await self._patch({"state": True})
            return

        transition = self._transition(kwargs)
        wants_change = any(k in kwargs for k in (ATTR_RGB_COLOR, ATTR_COLOR_TEMP_KELVIN, ATTR_BRIGHTNESS))
        # RGB outputs: switch on first so colour changes are visible. Dimmers turn
        # on by themselves when a level is set (avoids a flash at the old level).
        if self._kind != "dimmer" and not self.is_on:
            await self._command("turn_on")
            if not wants_change:
                return
        sent = False
        if ATTR_RGB_COLOR in kwargs:
            r, g, b = kwargs[ATTR_RGB_COLOR]
            await self._command("set_color", [f"#{r:02x}{g:02x}{b:02x}", transition])
            sent = True
        elif ATTR_COLOR_TEMP_KELVIN in kwargs:
            await self._command("set_temperature", [int(kwargs[ATTR_COLOR_TEMP_KELVIN]), transition])
            sent = True

        if ATTR_BRIGHTNESS in kwargs:
            pct = max(1, round(brightness_to_value(PCT_RANGE, kwargs[ATTR_BRIGHTNESS])))
            command = "set_level" if self._kind == "dimmer" else "set_brightness"
            await self._command(command, [pct, transition])
            sent = True

        if not sent:
            await self._command("turn_on")

    async def async_turn_off(self, **kwargs: Any) -> None:
        if self._kind == "relay" and not self.device.has_command("turn_off"):
            await self._patch({"state": False})
            return
        await self._command("turn_off")
