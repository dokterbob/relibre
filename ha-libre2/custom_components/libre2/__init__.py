"""The FreeStyle Libre 2 (BLE) integration."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback

from libre2_ble import CalibrationInfo, Libre2Sensor

from .const import (
    CONF_ADDRESS,
    CONF_CALIBRATION,
    CONF_PATCH_INFO,
    CONF_UID,
    CONF_UNLOCK_CODE,
    CONF_UNLOCK_COUNT,
    CONF_US_SENSOR,
    DOMAIN,
)
from .device import Libre2Device

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BINARY_SENSOR]

type Libre2ConfigEntry = ConfigEntry[Libre2Device]


def _calibration_from_entry(data: dict) -> CalibrationInfo | None:
    cal = data.get(CONF_CALIBRATION)
    if not cal:
        return None
    return CalibrationInfo(
        i1=cal["i1"], i2=cal["i2"], i3=cal["i3"],
        i4=cal["i4"], i5=cal["i5"], i6=cal["i6"],
    )


async def async_setup_entry(hass: HomeAssistant, entry: Libre2ConfigEntry) -> bool:
    """Set up a Libre 2 sensor from a config entry."""
    data = entry.data
    sensor = Libre2Sensor(
        uid=bytes.fromhex(data[CONF_UID]),
        patch_info=bytes.fromhex(data[CONF_PATCH_INFO]),
        unlock_code=int(data[CONF_UNLOCK_CODE]),
        unlock_count=int(data[CONF_UNLOCK_COUNT]),
        calibration=_calibration_from_entry(data),
        us_sensor=bool(data.get(CONF_US_SENSOR, False)),
    )

    @callback
    def _persist_unlock_count(new_count: int) -> None:
        """Persist the incremented per-connection unlock count."""
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_UNLOCK_COUNT: new_count}
        )

    device = Libre2Device(
        hass,
        address=data[CONF_ADDRESS],
        sensor=sensor,
        on_unlock_count_changed=_persist_unlock_count,
    )
    entry.runtime_data = device

    await device.async_start()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: Libre2ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        await entry.runtime_data.async_stop()
    return unload_ok


async def _async_update_listener(
    hass: HomeAssistant, entry: Libre2ConfigEntry
) -> None:
    """Reload when options change (e.g. alarm thresholds)."""
    await hass.config_entries.async_reload(entry.entry_id)
