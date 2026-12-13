"""Base entity for the Libre 2 integration."""

from __future__ import annotations

from homeassistant.core import callback
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN
from .device import Libre2Device


class Libre2Entity(Entity):
    """Base entity that pushes updates from the connection manager."""

    _attr_should_poll = False
    _attr_has_entity_name = True

    def __init__(self, device: Libre2Device) -> None:
        self._device = device
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device.address)},
            connections={(CONNECTION_BLUETOOTH, device.address)},
            name=device.name,
            manufacturer="Abbott",
            model="FreeStyle Libre 2",
            serial_number=device.sensor.serial,
        )

    @property
    def available(self) -> bool:
        return self._device.available

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            self._device.register_callback(self._handle_update)
        )

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()
