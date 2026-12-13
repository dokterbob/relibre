"""Persistent BLE connection manager for a FreeStyle Libre 2 sensor.

Keeps one active GATT connection open, writes the login/unlock payload, and
subscribes to the composite-raw-data notifications (one ~46-byte packet per
minute, delivered as 20 + 18 + 8 byte chunks). Decrypts each packet with
libre2-ble and pushes readings to registered entity callbacks. Reconnects with
exponential backoff. Modeled on the yalexs_ble / switchbot active-connection
integrations.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable

from bleak.backends.device import BLEDevice
from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak_retry_connector import (
    BleakClientWithServiceCache,
    BleakNotFoundError,
    establish_connection,
)
from homeassistant.components import bluetooth
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback

from libre2_ble import (
    NOTIFY_CHAR_UUID,
    WRITE_CHAR_UUID,
    DecryptionError,
    Libre2Packet,
    Libre2Sensor,
)

from .const import (
    CONNECT_TIMEOUT,
    RECONNECT_BACKOFF_MAX,
    RECONNECT_BACKOFF_START,
)

_LOGGER = logging.getLogger(__name__)

_FULL_PACKET_LEN = 46
_CHUNK_START_LEN = 20


class Libre2Device:
    """Manages the live connection to one Libre 2 sensor."""

    def __init__(
        self,
        hass: HomeAssistant,
        address: str,
        sensor: Libre2Sensor,
        on_unlock_count_changed: Callable[[int], None] | None = None,
    ) -> None:
        self.hass = hass
        self.address = address
        self.sensor = sensor
        self._on_unlock_count_changed = on_unlock_count_changed

        self._client: BleakClientWithServiceCache | None = None
        self._buffer = bytearray()
        self._listeners: list[Callable[[], None]] = []
        self._cancel_bluetooth_callback: CALLBACK_TYPE | None = None
        self._connect_task: asyncio.Task | None = None
        self._stopped = False
        self._connected = False
        self._backoff = RECONNECT_BACKOFF_START
        self._connect_lock = asyncio.Lock()

        self.latest_packet: Libre2Packet | None = None
        self.last_update_success = False

    # --- public API for entities ---

    @property
    def name(self) -> str:
        return self.sensor.serial

    @property
    def available(self) -> bool:
        return self._connected and self.last_update_success

    @callback
    def register_callback(self, update_callback: Callable[[], None]) -> CALLBACK_TYPE:
        """Register an entity update callback; returns an unregister function."""

        def _unregister() -> None:
            if update_callback in self._listeners:
                self._listeners.remove(update_callback)

        self._listeners.append(update_callback)
        return _unregister

    @callback
    def _notify_listeners(self) -> None:
        for update_callback in list(self._listeners):
            update_callback()

    # --- lifecycle ---

    async def async_start(self) -> None:
        """Start tracking advertisements and open the connection."""
        self._stopped = False
        self._cancel_bluetooth_callback = bluetooth.async_register_callback(
            self.hass,
            self._async_on_advertisement,
            {"address": self.address, "connectable": True},
            bluetooth.BluetoothScanningMode.ACTIVE,
        )
        self._schedule_connect()

    async def async_stop(self) -> None:
        """Stop and disconnect."""
        self._stopped = True
        if self._cancel_bluetooth_callback is not None:
            self._cancel_bluetooth_callback()
            self._cancel_bluetooth_callback = None
        if self._connect_task is not None:
            self._connect_task.cancel()
            self._connect_task = None
        await self._disconnect()

    @callback
    def _async_on_advertisement(
        self,
        service_info: bluetooth.BluetoothServiceInfoBleak,
        change: bluetooth.BluetoothChange,
    ) -> None:
        """Seeing the sensor advertise is a good moment to (re)connect."""
        if not self._connected:
            self._schedule_connect()

    @callback
    def _schedule_connect(self) -> None:
        if self._stopped:
            return
        if self._connect_task is not None and not self._connect_task.done():
            return
        self._connect_task = self.hass.async_create_task(self._connect_loop())

    # --- connection loop ---

    async def _connect_loop(self) -> None:
        async with self._connect_lock:
            while not self._stopped and not self._connected:
                try:
                    await self._connect_once()
                    self._backoff = RECONNECT_BACKOFF_START
                    return
                except asyncio.CancelledError:
                    raise
                except Exception as err:  # noqa: BLE001 - log and retry
                    _LOGGER.debug(
                        "Libre2 %s: connection attempt failed: %s",
                        self.sensor.serial,
                        err,
                    )
                    await asyncio.sleep(self._backoff)
                    self._backoff = min(self._backoff * 2, RECONNECT_BACKOFF_MAX)

    async def _connect_once(self) -> None:
        ble_device = bluetooth.async_ble_device_from_address(
            self.hass, self.address, connectable=True
        )
        if ble_device is None:
            raise BleakNotFoundError(
                f"No connectable Bluetooth adapter is in range of {self.sensor.serial}"
            )

        self._buffer = bytearray()
        # A fresh client each connection — never reuse a BleakClient across reconnects.
        client = await establish_connection(
            client_class=BleakClientWithServiceCache,
            device=ble_device,
            name=self.sensor.serial,
            disconnected_callback=self._disconnected_callback,
            max_attempts=4,
            use_services_cache=True,
            ble_device_callback=lambda: bluetooth.async_ble_device_from_address(
                self.hass, self.address, connectable=True
            )
            or ble_device,
            timeout=CONNECT_TIMEOUT,
        )
        self._client = client

        # Write the one-shot login/unlock payload, then persist the next count.
        payload = self.sensor.unlock_payload()
        await client.write_gatt_char(WRITE_CHAR_UUID, payload, response=False)
        self.sensor.unlock_count += 1
        if self._on_unlock_count_changed is not None:
            self._on_unlock_count_changed(self.sensor.unlock_count)

        await client.start_notify(NOTIFY_CHAR_UUID, self._notification_handler)
        self._connected = True
        _LOGGER.debug("Libre2 %s: connected and subscribed", self.sensor.serial)

    def _disconnected_callback(self, _client) -> None:
        _LOGGER.debug("Libre2 %s: disconnected", self.sensor.serial)
        self._connected = False
        self.last_update_success = False
        self._client = None
        self._buffer = bytearray()
        self._notify_listeners()
        if not self._stopped:
            self._schedule_connect()

    async def _disconnect(self) -> None:
        client = self._client
        self._client = None
        self._connected = False
        if client is not None:
            try:
                await client.stop_notify(NOTIFY_CHAR_UUID)
            except Exception:  # noqa: BLE001
                pass
            try:
                await client.disconnect()
            except Exception:  # noqa: BLE001
                pass

    # --- notification handling ---

    @callback
    def _notification_handler(
        self, _sender: BleakGATTCharacteristic, data: bytearray
    ) -> None:
        # A 20-byte chunk marks the start of a new 46-byte packet.
        if len(data) == _CHUNK_START_LEN:
            self._buffer = bytearray(data)
        else:
            self._buffer += data

        if len(self._buffer) < _FULL_PACKET_LEN:
            return

        packet_bytes = bytes(self._buffer[:_FULL_PACKET_LEN])
        self._buffer = bytearray()

        try:
            packet = self.sensor.decrypt_packet(packet_bytes)
        except DecryptionError as err:
            _LOGGER.debug("Libre2 %s: packet decrypt failed: %s", self.sensor.serial, err)
            self.last_update_success = False
            self._notify_listeners()
            return

        self.latest_packet = packet
        self.last_update_success = True
        self._notify_listeners()
