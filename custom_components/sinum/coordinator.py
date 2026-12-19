"""Data coordinator for a Sinum central unit."""
from __future__ import annotations

import asyncio
import logging
from collections import deque
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    SinumApiError,
    SinumAuthError,
    SinumClient,
    SinumConnectionError,
    SinumError,
    SinumTimeoutError,
    frame_types,
    iter_events,
)
from .const import (
    CONF_IMPORT_SATEL,
    CONF_SCAN_INTERVAL,
    CONF_USE_WEBSOCKET,
    DEFAULT_IMPORT_SATEL,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_USE_WEBSOCKET,
    DEVICE_CLASSES,
    DOMAIN,
    WS_RECONNECT_DELAY,
    WS_REFRESH_DELAY,
)
from .model import Catalog, SinumDevice

_LOGGER = logging.getLogger(__name__)

# Polling interval while the WebSocket delivers live updates.
WS_POLL_INTERVAL = timedelta(seconds=120)

# Rooms, scenes and parent devices change rarely: refresh them every N polls.
METADATA_EVERY = 20


@dataclass
class SinumData:
    """Snapshot of the central unit."""

    info: dict[str, Any] = field(default_factory=dict)
    devices: dict[str, SinumDevice] = field(default_factory=dict)
    parents: dict[str, dict[str, Any]] = field(default_factory=dict)
    rooms: dict[int, dict[str, Any]] = field(default_factory=dict)
    scenes: dict[int, dict[str, Any]] = field(default_factory=dict)

    @property
    def uid(self) -> str:
        return str(self.info.get("uid") or self.info.get("tdfp_uuid") or "")

    @property
    def region(self) -> str:
        locale = self.info.get("locale") or {}
        return str(locale.get("region") or self.info.get("id_reg") or "eu").lower()

    def room_name(self, room_id: int | None) -> str | None:
        room = self.rooms.get(room_id) if room_id else None
        return room.get("name") if room else None


type SinumConfigEntry = ConfigEntry[SinumCoordinator]


class SinumCoordinator(DataUpdateCoordinator[SinumData]):
    """Polls the central unit and listens to its WebSocket."""

    config_entry: SinumConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: SinumConfigEntry,
        client: SinumClient,
        catalog: Catalog,
    ) -> None:
        interval = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=interval),
            request_refresh_debouncer=Debouncer(hass, _LOGGER, cooldown=WS_REFRESH_DELAY, immediate=False),
        )
        self._poll_interval = timedelta(seconds=interval)
        self._skip_satel = not entry.options.get(CONF_IMPORT_SATEL, DEFAULT_IMPORT_SATEL)
        self.client = client
        self.catalog = catalog
        self._poll_count = 0
        self._ws_task: asyncio.Task | None = None
        self.ws_connected = False
        self.ws_auth_mode: str | None = None
        self.ws_auth_rejected: list[str] = []
        self.ws_samples: deque[Any] = deque(maxlen=25)  # for diagnostics

    # ------------------------------------------------------------ polling
    async def _async_update_data(self) -> SinumData:
        previous = self.data or SinumData()
        try:
            if not previous.info:
                info = await self.client.get_info()
            else:
                info = previous.info
            devices_raw = await self.client.get_devices()
            refresh_meta = self._poll_count % METADATA_EVERY == 0
            self._poll_count += 1
            if refresh_meta:
                parents_raw, rooms, scenes = await asyncio.gather(
                    self.client.get_parent_devices(),
                    self.client.get_rooms(),
                    self.client.get_scenes(),
                    return_exceptions=True,
                )
            else:
                parents_raw = rooms = scenes = None
        except SinumAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except SinumTimeoutError as err:
            if previous.devices:
                _LOGGER.debug("Device bus timeout, keeping previous state: %s", err)
                return previous
            raise UpdateFailed(str(err)) from err
        except SinumError as err:
            raise UpdateFailed(str(err)) from err

        data = SinumData(info=info, parents=previous.parents, rooms=previous.rooms, scenes=previous.scenes)
        for dclass, items in (devices_raw or {}).items():
            for item in items or []:
                if not isinstance(item, dict) or "id" not in item:
                    continue
                item.setdefault("class", dclass)
                if self._skip_satel and is_satel_device(item):
                    continue
                device = SinumDevice(item, self.catalog)
                data.devices[device.key] = device

        if isinstance(parents_raw, dict):
            data.parents = {}
            for pclass, items in parents_raw.items():
                for item in items or []:
                    if not isinstance(item, dict) or "id" not in item:
                        continue
                    if self._skip_satel and is_satel_parent(item):
                        continue
                    data.parents[f"{parent_class(item, pclass)}:{item['id']}"] = item
        elif isinstance(parents_raw, Exception):
            _LOGGER.debug("Parent devices not refreshed: %s", parents_raw)
        if isinstance(rooms, list):
            data.rooms = {r["id"]: r for r in rooms if isinstance(r, dict) and "id" in r}
        if isinstance(scenes, list):
            data.scenes = {s["id"]: s for s in scenes if isinstance(s, dict) and "id" in s}
        return data

    # ------------------------------------------------------------ writing
    async def async_command(self, device: SinumDevice, command: str, value: Any = None) -> None:
        try:
            result = await self.client.send_command(device.device_class, device.id, command, value)
        except SinumApiError as err:
            raise HomeAssistantError(f"Sinum rejected '{command}' for {device.name}: {err.message}") from err
        except SinumError as err:
            raise HomeAssistantError(f"Sinum command '{command}' failed: {err}") from err
        self._apply_device_update(result)
        await self.async_request_refresh()

    async def async_patch(self, device: SinumDevice, changes: dict[str, Any]) -> None:
        try:
            result = await self.client.patch_device(device.device_class, device.id, changes)
        except SinumApiError as err:
            raise HomeAssistantError(f"Sinum rejected change for {device.name}: {err.message}") from err
        except SinumError as err:
            raise HomeAssistantError(f"Sinum update failed: {err}") from err
        self._apply_device_update(result)
        await self.async_request_refresh()

    async def async_activate_scene(self, scene_id: int) -> None:
        try:
            await self.client.activate_scene(scene_id)
        except SinumError as err:
            raise HomeAssistantError(f"Scene activation failed: {err}") from err

    @callback
    def _apply_device_update(self, payload: Any) -> bool:
        """Merge a returned device object into the current data."""
        if not self.data or not isinstance(payload, dict):
            return False
        if "id" not in payload or "class" not in payload or "type" not in payload:
            return False
        key = SinumDevice.make_key(payload["class"], payload["id"])
        current = self.data.devices.get(key)
        if current is None:
            return False
        merged = {**current.data, **payload}
        self.data.devices[key] = SinumDevice(merged, self.catalog)
        self.async_set_updated_data(self.data)
        return True

    # ---------------------------------------------------------- websocket
    @callback
    def async_start_websocket(self) -> None:
        if not self.config_entry.options.get(CONF_USE_WEBSOCKET, DEFAULT_USE_WEBSOCKET):
            return
        self._ws_task = self.config_entry.async_create_background_task(
            self.hass, self._ws_loop(), f"{DOMAIN}_websocket"
        )

    async def async_stop_websocket(self) -> None:
        if self._ws_task:
            self._ws_task.cancel()
            self._ws_task = None
        self.ws_connected = False

    async def _ws_loop(self) -> None:
        delay = WS_RECONNECT_DELAY.total_seconds()
        modes = list(self.client.WS_AUTH_MODES)
        if self.ws_auth_mode in modes:  # start with the mode that worked before
            modes.remove(self.ws_auth_mode)
            modes.insert(0, self.ws_auth_mode)
        rejected: set[str] = set()
        while True:
            mode = next((m for m in modes if m not in rejected), None)
            if mode is None:
                _LOGGER.info(
                    "Sinum WebSocket does not accept the API token (tried: %s); using polling only",
                    ", ".join(modes),
                )
                self.ws_connected = False
                self.ws_auth_mode = "unsupported"
                return
            try:
                await self.client.listen(
                    self._on_ws_message,
                    on_connect=lambda mode=mode: self._on_ws_connect(mode),
                    auth_mode=mode,
                )
                _LOGGER.debug("Sinum WebSocket closed, reconnecting")
            except SinumAuthError as err:
                _LOGGER.debug("%s", err)
                rejected.add(mode)
                if mode not in self.ws_auth_rejected:
                    self.ws_auth_rejected.append(mode)
                self.ws_connected = False
                continue  # try the next mode right away
            except SinumConnectionError as err:
                _LOGGER.debug("Sinum WebSocket unavailable: %s", err)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - never let the listener die silently
                _LOGGER.exception("Unexpected error in Sinum WebSocket listener")
            self.ws_connected = False
            self.update_interval = self._poll_interval
            await asyncio.sleep(delay)

    @callback
    def _on_ws_connect(self, mode: str) -> None:
        self.ws_connected = True
        # Live updates arrive over the WebSocket; polling becomes a safety net.
        self.update_interval = max(self._poll_interval, WS_POLL_INTERVAL)
        if self.ws_auth_mode != mode:
            _LOGGER.info("Connected to the Sinum WebSocket (authentication: %s)", mode)
        self.ws_auth_mode = mode

    async def _on_ws_message(self, payload: Any) -> None:
        """Apply WebSocket events.

        ``device_state_changed`` carries only the changed properties of one
        device and is merged in place. Structural changes (devices, scenes,
        rooms added or edited) trigger a refresh; housekeeping events
        (clock, weather, updates) are ignored.
        """
        if not self.data:
            return
        sample = payload if not isinstance(payload, bytes) else repr(payload[:200])
        if not _is_noise(payload):
            self.ws_samples.append(sample)
        changed = False
        refresh = False
        for event_type, _details, event in iter_events(payload):
            if event_type == "device_state_changed" and isinstance(event, dict):
                key = SinumDevice.make_key(str(event.get("class", "")), event.get("id", -1))
                device = self.data.devices.get(key)
                if device is None:
                    ev_class = str(event.get("class", ""))
                    if ev_class in DEVICE_CLASSES and not (self._skip_satel and ev_class == "alarm_system"):
                        refresh = True
                    continue
                updates = {k: v for k, v in event.items() if k not in ("class", "id")}
                if updates:
                    self.data.devices[key] = SinumDevice({**device.data, **updates}, self.catalog)
                    changed = True
            elif event_type in IGNORED_EVENTS:
                continue
            elif any(word in event_type for word in ("device", "scene", "room", "parent")):
                refresh = True
        if changed:
            self.async_set_updated_data(self.data)
        if refresh:
            await self.async_request_refresh()


# WebSocket events that do not affect entities.
IGNORED_EVENTS = {"minute_changed", "update", "weather_changed", "weather", "notification", "ping"}


def _is_noise(payload: Any) -> bool:
    types = frame_types(payload)
    return bool(types) and types <= IGNORED_EVENTS


def is_satel_device(item: dict[str, Any]) -> bool:
    """Devices of a Satel panel connected to Sinum (not Sinum's own virtual alarm)."""
    return item.get("class") == "alarm_system" and str(item.get("variant", "")).startswith("satel")


def is_satel_parent(item: dict[str, Any]) -> bool:
    return str(item.get("type", "")).startswith("satel") or str(item.get("firm", "")).lower() == "satel"


def parent_class(item: dict[str, Any], fallback: str) -> str:
    """'wtp_parent_device' / 'alarm_system_parent' -> device class ('wtp', 'alarm_system')."""
    cls = str(item.get("class") or fallback)
    for suffix in ("_parent_device", "_parent"):
        if cls.endswith(suffix):
            return cls[: -len(suffix)]
    return cls
