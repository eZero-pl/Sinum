"""Async client for the Sinum central unit local REST API (v1).

Kept free of Home Assistant imports so it can be split out into a standalone
PyPI package later. API reference: https://apidocs.sinum.tech
"""
from __future__ import annotations

import asyncio
import json as _json
import logging
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlencode

import aiohttp

_LOGGER = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 15
API_PREFIX = "/api/v1"

CLASS_PATH = {
    "wtp": "wtp",
    "tech": "tech",
    "virtual": "virtual",
    "system_module": "system-module",
    "sbus": "sbus",
    "slink": "slink",
    "smesh": "smesh",
    "lora": "lora",
    "modbus": "modbus",
    "alarm_system": "alarm-system",
    "video": "video",
    "custom_device_module": "custom-device-module",
}


class SinumError(Exception):
    """Base error."""


class SinumConnectionError(SinumError):
    """The central unit could not be reached."""


class SinumAuthError(SinumError):
    """The token was rejected."""


class SinumTimeoutError(SinumError):
    """The central unit answered 408 (device bus did not respond in time)."""


class SinumApiError(SinumError):
    """The API returned an error response."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"HTTP {status}: {message}")
        self.status = status
        self.message = message


def normalize_host(host: str) -> str:
    host = host.strip().rstrip("/")
    if not host.startswith(("http://", "https://")):
        host = f"http://{host}"
    return host


class SinumClient:
    """Minimal async client for the Sinum local API."""

    def __init__(
        self,
        host: str,
        token: str,
        session: aiohttp.ClientSession,
        *,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        self._base = normalize_host(host)
        self._token = token.strip()
        self._session = session
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        # The docs send the token as-is; some setups expect "Bearer". Detected once.
        self._auth_value: str | None = None

    @property
    def base_url(self) -> str:
        return self._base

    @property
    def ws_url(self) -> str:
        return self._base.replace("http", "ws", 1) + API_PREFIX + "/ws"

    @property
    def auth_header(self) -> dict[str, str]:
        return {"Authorization": self._auth_value or self._token}

    # ------------------------------------------------------------------ core
    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: dict[str, Any] | None = None,
    ) -> Any:
        url = f"{self._base}{API_PREFIX}{path}"
        candidates = [self._auth_value] if self._auth_value else [self._token, f"Bearer {self._token}"]
        last_auth_error: SinumAuthError | None = None
        for auth in candidates:
            try:
                async with self._session.request(
                    method,
                    url,
                    json=json,
                    params=params,
                    headers={"Authorization": auth, "Accept": "application/json"},
                    timeout=self._timeout,
                ) as resp:
                    if resp.status in (401, 403):
                        last_auth_error = SinumAuthError(f"Token rejected ({resp.status})")
                        continue
                    self._auth_value = auth
                    if resp.status == 408:
                        raise SinumTimeoutError(f"{method} {path} timed out on the device bus")
                    if resp.status >= 400:
                        text = await resp.text()
                        raise SinumApiError(resp.status, _error_text(text))
                    if resp.status == 204:
                        return None
                    body = await resp.read()
                    if not body:
                        return None
                    try:
                        return _json.loads(body)
                    except ValueError:
                        return body
            except (TimeoutError, aiohttp.ClientConnectionError) as err:
                raise SinumConnectionError(f"Cannot reach {self._base}: {err}") from err
            except aiohttp.ClientError as err:
                raise SinumConnectionError(str(err)) from err
        raise last_auth_error or SinumAuthError("Token rejected")

    @staticmethod
    def _data(payload: Any) -> Any:
        if isinstance(payload, dict) and "data" in payload:
            return payload["data"]
        return payload

    # --------------------------------------------------------------- reading
    async def get_info(self) -> dict[str, Any]:
        return self._data(await self._request("GET", "/info"))

    async def get_devices(self, modified_since: int | None = None) -> dict[str, list[dict]]:
        """All devices, grouped by class (wtp, sbus, virtual, ...)."""
        params = {"modified_since": modified_since} if modified_since else None
        data = self._data(await self._request("GET", "/devices", params=params))
        return data if isinstance(data, dict) else {}

    async def get_device(self, device_class: str, device_id: int) -> dict[str, Any]:
        return self._data(await self._request("GET", f"/devices/{CLASS_PATH[device_class]}/{device_id}"))

    async def get_parent_devices(self) -> dict[str, list[dict]]:
        data = self._data(await self._request("GET", "/parent-devices"))
        return data if isinstance(data, dict) else {}

    async def get_rooms(self) -> list[dict[str, Any]]:
        return self._data(await self._request("GET", "/rooms")) or []

    async def get_scenes(self) -> list[dict[str, Any]]:
        return self._data(await self._request("GET", "/scenes")) or []

    async def get_snapshot(self, device_id: int) -> dict[str, Any]:
        return self._data(await self._request("GET", f"/devices/video/{device_id}/snapshot"))

    # --------------------------------------------------------------- writing
    async def send_command(
        self,
        device_class: str,
        device_id: int,
        command: str,
        value: Any = None,
    ) -> dict[str, Any] | None:
        """POST /devices/{class}/{id}/command/{command}.

        The API expects the body as {command: value}; commands without
        parameters ignore the body.
        """
        body = {command: value} if value is not None else {}
        result = await self._request(
            "POST",
            f"/devices/{CLASS_PATH[device_class]}/{device_id}/command/{command}",
            json=body,
        )
        return self._data(result) if result is not None else None

    async def patch_device(self, device_class: str, device_id: int, changes: dict[str, Any]) -> dict[str, Any] | None:
        result = await self._request("PATCH", f"/devices/{CLASS_PATH[device_class]}/{device_id}", json=changes)
        return self._data(result) if result is not None else None

    async def activate_scene(self, scene_id: int) -> None:
        await self._request("POST", f"/scenes/{scene_id}/activate", json={})

    # -------------------------------------------------------------- realtime
    # The Sinum web panel opens /api/v1/ws?access_token=<token>. The other
    # variants are kept as fallbacks for other firmware versions.
    WS_AUTH_MODES = ("query_access_token", "header", "bearer", "query_token")

    def _ws_connect_args(self, mode: str) -> tuple[str, dict[str, Any]]:
        url = self.ws_url
        kwargs: dict[str, Any] = {}
        if mode == "header":
            kwargs["headers"] = {"Authorization": self._auth_value or self._token}
        elif mode == "bearer":
            kwargs["headers"] = {"Authorization": f"Bearer {self._token}"}
        elif mode == "query_token":
            url += "?" + urlencode({"token": self._token})
        elif mode == "query_access_token":
            url += "?" + urlencode({"access_token": self._token})
        return url, kwargs

    async def listen(
        self,
        on_message: Callable[[Any], Awaitable[None] | None],
        on_connect: Callable[[], None] | None = None,
        *,
        auth_mode: str = "header",
    ) -> None:
        """Connect to the WebSocket and call ``on_message`` for every frame.

        Frames look like ``[{"data": {"type": ..., "details": ..., "payload": ...}}]``.
        Returns when the connection closes. Raises SinumAuthError when the
        central unit answers "unauthorized" for this ``auth_mode``.
        """
        url, kwargs = self._ws_connect_args(auth_mode)
        try:
            async with self._session.ws_connect(
                url, heartbeat=30, timeout=aiohttp.ClientWSTimeout(ws_close=10), **kwargs
            ) as ws:
                connected = False
                async for msg in ws:
                    if msg.type == aiohttp.WSMsgType.TEXT:
                        try:
                            payload = msg.json()
                        except ValueError:
                            payload = msg.data
                    elif msg.type == aiohttp.WSMsgType.BINARY:
                        payload = msg.data
                    else:
                        break
                    if "unauthorized" in frame_types(payload):
                        raise SinumAuthError(f"WebSocket unauthorized ({auth_mode})")
                    if not connected:
                        connected = True
                        if on_connect:
                            on_connect()
                    result = on_message(payload)
                    if asyncio.iscoroutine(result):
                        await result
        except aiohttp.WSServerHandshakeError as err:
            if err.status in (401, 403):
                raise SinumAuthError(f"WebSocket token rejected ({auth_mode})") from err
            raise SinumConnectionError(f"WebSocket handshake failed: {err.status}") from err
        except (TimeoutError, aiohttp.ClientError) as err:
            # never let the token from the URL end up in a log
            raise SinumConnectionError(f"WebSocket error: {err}".replace(self._token, "***")) from err


def iter_events(payload: Any):
    """Yield (type, details, payload) for each event in a WebSocket frame.

    Frames are lists like:
    [{"data": {"type": "device_state_changed", "details": "temperature",
               "payload": {"class": "wtp", "id": 12, "temperature": 197}}}]
    """
    items = payload if isinstance(payload, list) else [payload]
    for item in items:
        if not isinstance(item, dict):
            continue
        data = item.get("data", item)
        if isinstance(data, dict) and isinstance(data.get("type"), str):
            yield data["type"], data.get("details"), data.get("payload")


def frame_types(payload: Any) -> set[str]:
    """Event types in a WebSocket frame (a list of {"data": {"type": ...}})."""
    items = payload if isinstance(payload, list) else [payload]
    types: set[str] = set()
    for item in items:
        if isinstance(item, dict):
            data = item.get("data", item)
            if isinstance(data, dict) and isinstance(data.get("type"), str):
                types.add(data["type"])
    return types


def _error_text(text: str) -> str:
    """Extract a readable message from the API error envelope."""
    try:
        payload = _json.loads(text)
    except ValueError:
        return text[:200]
    err = payload.get("error", payload) if isinstance(payload, dict) else payload
    if isinstance(err, dict):
        msg = err.get("message", err)
        if isinstance(msg, dict):
            return str(msg.get("text") or msg)
        return str(msg)
    return str(err)[:200]
