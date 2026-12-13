"""Binary sensors (low/high glucose alarms) for the Libre 2 integration."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import Libre2ConfigEntry
from .const import (
    CONF_HIGH_THRESHOLD,
    CONF_LOW_THRESHOLD,
    DEFAULT_HIGH_THRESHOLD,
    DEFAULT_LOW_THRESHOLD,
)
from .device import Libre2Device
from .entity import Libre2Entity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: Libre2ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Libre 2 binary sensors."""
    device = entry.runtime_data
    low = entry.options.get(CONF_LOW_THRESHOLD, DEFAULT_LOW_THRESHOLD)
    high = entry.options.get(CONF_HIGH_THRESHOLD, DEFAULT_HIGH_THRESHOLD)
    async_add_entities(
        [
            LowGlucoseBinarySensor(device, low),
            HighGlucoseBinarySensor(device, high),
        ]
    )


class _ThresholdBinarySensor(Libre2Entity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.SAFETY

    def _current_mgdl(self) -> float | None:
        packet = self._device.latest_packet
        if packet is None or packet.current is None or packet.current.has_error:
            return None
        return packet.current.value_mgdl


class LowGlucoseBinarySensor(_ThresholdBinarySensor):
    _attr_translation_key = "glucose_low"
    _attr_icon = "mdi:arrow-down-bold"

    def __init__(self, device: Libre2Device, threshold: int) -> None:
        super().__init__(device)
        self._threshold = threshold
        self._attr_unique_id = f"{device.address}_glucose_low"

    @property
    def is_on(self) -> bool | None:
        value = self._current_mgdl()
        if value is None:
            return None
        return value < self._threshold


class HighGlucoseBinarySensor(_ThresholdBinarySensor):
    _attr_translation_key = "glucose_high"
    _attr_icon = "mdi:arrow-up-bold"

    def __init__(self, device: Libre2Device, threshold: int) -> None:
        super().__init__(device)
        self._threshold = threshold
        self._attr_unique_id = f"{device.address}_glucose_high"

    @property
    def is_on(self) -> bool | None:
        value = self._current_mgdl()
        if value is None:
            return None
        return value > self._threshold
