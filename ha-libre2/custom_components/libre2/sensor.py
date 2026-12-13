"""Sensor entities for the Libre 2 integration."""

from __future__ import annotations

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from libre2_ble import trend_rate_mgdl_per_min

from . import Libre2ConfigEntry
from .const import MGDL_PER_MMOLL
from .device import Libre2Device
from .entity import Libre2Entity

UNIT_MGDL = "mg/dL"
UNIT_MMOLL = "mmol/L"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: Libre2ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Libre 2 sensors."""
    device = entry.runtime_data
    async_add_entities(
        [
            GlucoseMgdlSensor(device),
            GlucoseMmollSensor(device),
            GlucoseRawSensor(device),
            TrendRateSensor(device),
            SensorAgeSensor(device),
        ]
    )


class GlucoseMgdlSensor(Libre2Entity, SensorEntity):
    _attr_translation_key = "glucose_mgdl"
    _attr_native_unit_of_measurement = UNIT_MGDL
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:diabetes"

    def __init__(self, device: Libre2Device) -> None:
        super().__init__(device)
        self._attr_unique_id = f"{device.address}_glucose_mgdl"

    @property
    def native_value(self) -> float | None:
        packet = self._device.latest_packet
        if packet is None or packet.current is None:
            return None
        return packet.current.value_mgdl


class GlucoseMmollSensor(Libre2Entity, SensorEntity):
    _attr_translation_key = "glucose_mmoll"
    _attr_native_unit_of_measurement = UNIT_MMOLL
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:diabetes"

    def __init__(self, device: Libre2Device) -> None:
        super().__init__(device)
        self._attr_unique_id = f"{device.address}_glucose_mmoll"

    @property
    def native_value(self) -> float | None:
        packet = self._device.latest_packet
        if packet is None or packet.current is None:
            return None
        return packet.current.value_mmoll


class GlucoseRawSensor(Libre2Entity, SensorEntity):
    _attr_translation_key = "glucose_raw"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_entity_registry_enabled_default = False
    _attr_icon = "mdi:diabetes"

    def __init__(self, device: Libre2Device) -> None:
        super().__init__(device)
        self._attr_unique_id = f"{device.address}_glucose_raw"

    @property
    def native_value(self) -> int | None:
        packet = self._device.latest_packet
        if packet is None or packet.current is None or packet.current.has_error:
            return None
        return packet.current.raw_glucose


class TrendRateSensor(Libre2Entity, SensorEntity):
    _attr_translation_key = "trend_rate"
    _attr_native_unit_of_measurement = "mg/dL/min"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:trending-up"

    def __init__(self, device: Libre2Device) -> None:
        super().__init__(device)
        self._attr_unique_id = f"{device.address}_trend_rate"

    @property
    def native_value(self) -> float | None:
        packet = self._device.latest_packet
        if packet is None:
            return None
        rate = trend_rate_mgdl_per_min(packet)
        return round(rate, 2) if rate is not None else None


class SensorAgeSensor(Libre2Entity, SensorEntity):
    _attr_translation_key = "sensor_age"
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_entity_registry_enabled_default = False

    def __init__(self, device: Libre2Device) -> None:
        super().__init__(device)
        self._attr_unique_id = f"{device.address}_sensor_age"

    @property
    def native_value(self) -> int | None:
        packet = self._device.latest_packet
        return packet.wear_time_minutes if packet is not None else None
