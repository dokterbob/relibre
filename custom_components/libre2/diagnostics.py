"""Diagnostics for the Libre 2 integration, safe to attach to a public issue."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from libre2_ble import security_generation

from . import Libre2ConfigEntry
from .const import CONF_CALIBRATION, CONF_PATCH_INFO, CONF_UNLOCK_COUNT


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: Libre2ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry.

    Lists what is included instead of redacting the rest, so a field added to the
    entry later cannot leak. Left out on purpose: UID, serial number, patch info,
    unlock code, MAC address, calibration values, names and glucose readings.
    """
    device = entry.runtime_data
    packet = device.latest_packet
    current = packet.current if packet is not None else None
    return {
        "security_generation": security_generation(
            bytes.fromhex(entry.data[CONF_PATCH_INFO])
        ),
        "unlock_count": entry.data[CONF_UNLOCK_COUNT],
        "has_calibration": bool(entry.data.get(CONF_CALIBRATION)),
        "options": dict(entry.options),
        "available": device.available,
        "received_packet": packet is not None,
        "sensor_age_minutes": packet.wear_time_minutes if packet is not None else None,
        "current_reading_has_error": current.has_error if current is not None else None,
        "current_reading_has_mgdl": (
            current.value_mgdl is not None if current is not None else None
        ),
    }
