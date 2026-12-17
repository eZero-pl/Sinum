#!/usr/bin/env python3
"""
Zrzut danych z lokalnego API centrali Sinum - materiał do budowy integracji Home Assistant.

Użycie:
    python3 sinum_dump.py <IP_CENTRALI> <TOKEN_API>

Token API wygenerujesz w panelu webowym centrali (Ustawienia -> API / Tokeny).
Skrypt tylko CZYTA (same żądania GET), niczego nie zmienia w centrali.
Wyniki trafiają do katalogu ./sinum_dump/ - spakuj go i podeślij.
Wrażliwe pola (tokeny, hasła, e-maile, MAC, numery seryjne) są zamazywane.

Wymaga tylko Pythona 3.8+ (bez dodatkowych bibliotek).
Opcjonalnie: pip install websockets  -> nagra też 60 s zdarzeń z WebSocketu.
"""
import asyncio
import json
import os
import re
import sys
import urllib.error
import urllib.request

if len(sys.argv) < 3:
    print(__doc__)
    sys.exit(1)

HOST = sys.argv[1].strip().rstrip("/")
if not HOST.startswith("http"):
    HOST = "http://" + HOST
TOKEN = sys.argv[2].strip()
OUT = "sinum_dump"
os.makedirs(OUT, exist_ok=True)

# Kandydackie ścieżki - część może nie istnieć na danym firmware, to normalne.
PATHS = [
    "/api/v1/devices",
    "/api/v1/devices/wtp",
    "/api/v1/devices/tech",
    "/api/v1/devices/virtual",
    "/api/v1/devices/sbus",
    "/api/v1/devices/slink",
    "/api/v1/devices/smesh",
    "/api/v1/devices/lora",
    "/api/v1/devices/modbus",
    "/api/v1/devices/video",
    "/api/v1/devices/alarm-system",
    "/api/v1/devices/ocpp",
    "/api/v1/devices/custom-device-module",
    "/api/v1/devices/system-module",
    "/api/v1/parent-devices/wtp",
    "/api/v1/parent-devices/sbus",
    "/api/v1/rooms",
    "/api/v1/scenes",
    "/api/v1/automations",
    "/api/v1/lua/variables",
    "/api/v1/energy-center",
    "/api/v1/settings/localization",
    "/api/v1/system",
    "/api/v1/system/info",
    "/api/v1/user-dashboard-ids",
    # Specyfikacja OpenAPI, jeśli centrala ją serwuje:
    "/api/v1/openapi.json",
    "/api/openapi.json",
    "/openapi.json",
    "/api/v1/swagger.json",
    "/swagger.json",
]

SENSITIVE_TOKENS = {
    "token", "password", "passwd", "secret", "apikey", "key", "email", "mail", "mac",
    "serial", "ssid", "latitude", "longitude", "lat", "lon", "lng", "address", "phone", "uuid",
}


def is_sensitive(key: str) -> bool:
    # rozbija "api_key", "macAddress", "serial-number" na słowa i porównuje całe słowa
    parts = re.split(r"[_\-\s]+|(?<=[a-z])(?=[A-Z])", str(key))
    words = {p.lower() for p in parts if p}
    return bool(words & SENSITIVE_TOKENS) or str(key).lower() in SENSITIVE_TOKENS


def scrub(obj):
    if isinstance(obj, dict):
        return {k: ("***" if is_sensitive(k) and not isinstance(v, (dict, list)) else scrub(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [scrub(x) for x in obj]
    return obj


def get(path, auth_header):
    req = urllib.request.Request(HOST + path, headers={"accept": "application/json", "Authorization": auth_header})
    with urllib.request.urlopen(req, timeout=15) as r:
        return r.status, r.read()


def detect_auth():
    """Sprawdza, w jakiej postaci centrala przyjmuje token."""
    for hdr in (TOKEN, "Bearer " + TOKEN):
        try:
            status, _ = get("/api/v1/devices", hdr)
            if status == 200:
                return hdr
        except urllib.error.HTTPError as e:
            if e.code not in (401, 403):
                return hdr
        except Exception as e:  # noqa: BLE001
            print(f"Nie mogę połączyć się z {HOST}: {e}")
            sys.exit(2)
    print("Centrala odrzuca token (401/403) w obu formatach. Sprawdź token.")
    sys.exit(3)


auth = detect_auth()
summary = {"host_reachable": True, "auth_format": "bearer" if auth.startswith("Bearer ") else "raw", "paths": {}}

for p in PATHS:
    name = p.strip("/").replace("/", "_") + ".json"
    try:
        status, body = get(p, auth)
        try:
            data = scrub(json.loads(body))
            with open(os.path.join(OUT, name), "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except json.JSONDecodeError:
            with open(os.path.join(OUT, name.replace(".json", ".txt")), "wb") as f:
                f.write(body[:200000])
        summary["paths"][p] = status
        print(f"OK   {status}  {p}")
    except urllib.error.HTTPError as e:
        summary["paths"][p] = e.code
        print(f"--   {e.code}  {p}")
    except Exception as e:  # noqa: BLE001
        summary["paths"][p] = str(e)
        print(f"ERR       {p}: {e}")


async def record_ws(seconds=60):
    try:
        import websockets  # type: ignore
    except ImportError:
        print("\n(Pominięto WebSocket - zainstaluj: pip install websockets)")
        return
    ws_url = HOST.replace("http", "ws", 1)
    for path in ("/api/v1/ws", "/api/v1/web-socket", "/ws"):
        events = []
        try:
            kwargs = {"open_timeout": 10}
            hdrs = {"Authorization": auth}
            try:
                conn = websockets.connect(ws_url + path, additional_headers=hdrs, **kwargs)
            except TypeError:
                conn = websockets.connect(ws_url + path, extra_headers=hdrs, **kwargs)
            async with conn as ws:
                print(f"\nWebSocket {path} połączony - przez {seconds} s przełączaj coś w aplikacji Sinum "
                      "(światło, roleta, temperatura zadana), żeby nagrać zdarzenia...")
                loop = asyncio.get_event_loop()
                end = loop.time() + seconds
                while loop.time() < end:
                    try:
                        msg = await asyncio.wait_for(ws.recv(), timeout=end - loop.time())
                    except TimeoutError:
                        break
                    try:
                        events.append(scrub(json.loads(msg)))
                    except (json.JSONDecodeError, TypeError):
                        events.append(str(msg)[:2000])
            with open(os.path.join(OUT, "websocket_events.json"), "w", encoding="utf-8") as f:
                json.dump({"path": path, "events": events}, f, ensure_ascii=False, indent=2)
            summary["websocket"] = {"path": path, "events": len(events)}
            print(f"Nagrano {len(events)} zdarzeń z {path}")
            return
        except Exception as e:  # noqa: BLE001
            print(f"WebSocket {path}: {e}")
    summary["websocket"] = "nie udało się połączyć"


asyncio.run(record_ws())

with open(os.path.join(OUT, "_summary.json"), "w", encoding="utf-8") as f:
    json.dump(summary, f, ensure_ascii=False, indent=2)

print(f"\nGotowe. Spakuj katalog '{OUT}' i podeślij (przejrzyj wcześniej, czy nie ma tam nic prywatnego).")
