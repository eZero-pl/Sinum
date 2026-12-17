"""Events: wall buttons (click, double click, hold...)."""
from __future__ import annotations

import re

from homeassistant.components.event import EventDeviceClass, EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import SinumConfigEntry, SinumCoordinator
from .entity import SinumEntity, entities_for
from .mapping import EntityPlan

# e.g. "button_1_clicked_10_times", "button_2_held_2_seconds", "button_1_released"
ACTION_RE = re.compile(r"^button_(?P<button>\d+)_(?P<verb>[a-z]+)(?:_(?P<count>\d+)_(?P<unit>[a-z]+))?$")
EVENT_TYPES = ["clicked", "held", "released", "pressed", "other"]


def parse_action(action: str) -> tuple[str, dict]:
    match = ACTION_RE.match(action or "")
    if not match:
        return "other", {"action": action}
    verb = match["verb"] if match["verb"] in EVENT_TYPES else "other"
    attrs: dict = {"action": action, "button": int(match["button"])}
    if match["count"]:
        attrs["clicks" if match["unit"] == "times" else "seconds"] = int(match["count"])
    return verb, attrs


async def async_setup_entry(
    hass: HomeAssistant, entry: SinumConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities(entities_for(entry.runtime_data, "event", SinumButtonEvent))


class SinumButtonEvent(SinumEntity, EventEntity):
    """Fires when the button's last action changes.

    Note: with polling, two identical actions in a row are seen as one; the
    WebSocket connection makes this reliable.
    """

    _attr_device_class = EventDeviceClass.BUTTON
    _attr_event_types = EVENT_TYPES

    def __init__(self, coordinator: SinumCoordinator, device_key: str, plan: EntityPlan) -> None:
        super().__init__(coordinator, device_key, plan)
        self._attr_name = None
        self._last_action = self.device.raw("action")

    @callback
    def _handle_coordinator_update(self) -> None:
        if self._device_key in self.coordinator.data.devices:
            action = self.device.raw("action")
            if action and action != self._last_action:
                event_type, attrs = parse_action(action)
                self._trigger_event(event_type, attrs)
            self._last_action = action
        super()._handle_coordinator_update()
