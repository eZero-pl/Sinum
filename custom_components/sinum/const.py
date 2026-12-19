"""Constants for the Sinum integration."""
from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "sinum"
MANUFACTURER: Final = "TECH Sterowniki"

CONF_SCAN_INTERVAL: Final = "scan_interval"
CONF_USE_WEBSOCKET: Final = "use_websocket"
CONF_CREATE_CONFIG_ENTITIES: Final = "create_config_entities"
CONF_IMPORT_SATEL: Final = "import_satel"

DEFAULT_SCAN_INTERVAL: Final = 15
MIN_SCAN_INTERVAL: Final = 5
MAX_SCAN_INTERVAL: Final = 300
DEFAULT_USE_WEBSOCKET: Final = True
DEFAULT_CREATE_CONFIG_ENTITIES: Final = True
# Satel panels have their own Home Assistant integration (satel_integra).
DEFAULT_IMPORT_SATEL: Final = False

# How long to wait after a WebSocket message before refreshing (debounce).
WS_REFRESH_DELAY: Final = 0.3
WS_RECONNECT_DELAY: Final = timedelta(seconds=30)

# Transition times sent with light commands (units of 0.1 s).
DEFAULT_TRANSITION_DS: Final = 5

# Device classes ("buses") as used in API paths and in the "class" field.
DEVICE_CLASSES: Final = (
    "wtp",
    "tech",
    "virtual",
    "system_module",
    "sbus",
    "slink",
    "smesh",
    "lora",
    "modbus",
    "alarm_system",
    "video",
    "custom_device_module",
)

# API path segment for each device class.
CLASS_PATH: Final = {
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

STATUS_AVAILABLE: Final = ("online", "service")

SERVICE_SEND_COMMAND: Final = "send_command"
SERVICE_SET_PROPERTY: Final = "set_property"
ATTR_COMMAND: Final = "command"
ATTR_BODY: Final = "body"
ATTR_PROPERTY: Final = "property"
ATTR_VALUE: Final = "value"
