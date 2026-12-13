"""Constants for the FreeStyle Libre 2 (BLE) integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "libre2"

# Config-entry data keys (all per-sensor secrets; never log their values).
CONF_ADDRESS: Final = "address"            # BLE MAC
CONF_UID: Final = "uid"                    # hex string, 8 bytes
CONF_PATCH_INFO: Final = "patch_info"      # hex string, 6 bytes
CONF_UNLOCK_CODE: Final = "unlock_code"    # int
CONF_UNLOCK_COUNT: Final = "unlock_count"  # int, incremented per connection
CONF_CALIBRATION: Final = "calibration"    # dict i1..i6 or None
CONF_US_SENSOR: Final = "us_sensor"        # bool
CONF_NAME: Final = "name"

# Options
CONF_LOW_THRESHOLD: Final = "low_threshold"      # mg/dL
CONF_HIGH_THRESHOLD: Final = "high_threshold"    # mg/dL
DEFAULT_LOW_THRESHOLD: Final = 70
DEFAULT_HIGH_THRESHOLD: Final = 180

# Connection tuning
CONNECT_TIMEOUT: Final = 20.0   # seconds; establish_connection is given >= 10 s
# A Libre 2 pushes one packet per minute; if we see nothing for well over a
# minute the connection is stale and should be torn down and retried.
STALE_PACKET_TIMEOUT: Final = 150.0  # seconds
RECONNECT_BACKOFF_START: Final = 5.0
RECONNECT_BACKOFF_MAX: Final = 300.0

MGDL_PER_MMOLL: Final = 18.0
