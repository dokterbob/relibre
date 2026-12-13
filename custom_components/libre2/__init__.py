"""The FreeStyle Libre 2 (BLE) integration."""

from __future__ import annotations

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
)
from .device import Libre2Device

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

    # Deliberately no update listener: it would also fire when the unlock count is
    # persisted, reloading (and so reconnecting) after every login. The options
    # and reconfigure flows schedule their own reload.
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await device.async_start()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: Libre2ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        await entry.runtime_data.async_stop()
    return unload_ok
