"""Constants for the FreeStyle Libre 2 (BLE) integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "libre2"

# Config-entry data keys (all per-sensor secrets; never log their values).
CONF_ADDRESS: Final = "address"            # BLE MAC
CONF_UID: Final = "uid"                    # hex string, 8 bytes
CONF_PATCH_INFO: Final = "patch_info"      # hex string, 6 bytes, as read when streaming was enabled
CONF_UNLOCK_CODE: Final = "unlock_code"    # int
CONF_UNLOCK_COUNT: Final = "unlock_count"  # int, last used; incremented before each login
CONF_CALIBRATION: Final = "calibration"    # dict i1..i6 or None
CONF_NAME: Final = "name"

# Options
CONF_LOW_THRESHOLD: Final = "low_threshold"      # mg/dL
CONF_HIGH_THRESHOLD: Final = "high_threshold"    # mg/dL
DEFAULT_LOW_THRESHOLD: Final = 70
DEFAULT_HIGH_THRESHOLD: Final = 180

# A Libre 2 pushes one packet per minute. Without a valid packet for this long
# the reading is stale: mark it unavailable and reconnect.
STALE_PACKET_TIMEOUT: Final = 150.0  # seconds
NOT_IN_RANGE_RETRY: Final = 30.0
RECONNECT_BACKOFF_START: Final = 5.0
RECONNECT_BACKOFF_MAX: Final = 300.0
