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
from datetime import datetime

from bleak import BleakClient, BleakError
from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak.backends.device import BLEDevice
from bleak_retry_connector import (
    BleakClientWithServiceCache,
    establish_connection,
)
from homeassistant.components import bluetooth
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later

from libre2_ble import (
    NOTIFY_CHAR_UUID,
    WRITE_CHAR_UUID,
    DecryptionError,
    Libre2Packet,
    Libre2Sensor,
)

from .const import (
    NOT_IN_RANGE_RETRY,
    RECONNECT_BACKOFF_MAX,
    RECONNECT_BACKOFF_START,
    STALE_PACKET_TIMEOUT,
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
        self._backoff = 0.0  # reset only by a valid packet, not by connecting
        self._cancel_watchdog: CALLBACK_TYPE | None = None
        self._decrypt_warned = False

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
        self._stop_watchdog()
        if (task := self._connect_task) is not None:
            self._connect_task = None
            task.cancel()
            # Wait, so an in-flight attempt cleans up its own client first.
            await asyncio.gather(task, return_exceptions=True)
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
        # A background task, so a sensor out of range never blocks HA startup.
        self._connect_task = self.hass.async_create_background_task(
            self._connect_loop(), f"libre2 connect {self.sensor.serial}"
        )

    # --- connection loop ---

    async def _connect_loop(self) -> None:
        while not self._stopped and not self._connected:
            if self._backoff:
                await asyncio.sleep(self._backoff)
            ble_device = bluetooth.async_ble_device_from_address(
                self.hass, self.address, connectable=True
            )
            if ble_device is None:
                await asyncio.sleep(NOT_IN_RANGE_RETRY)
                continue
            self._backoff = min(
                max(self._backoff * 2, RECONNECT_BACKOFF_START), RECONNECT_BACKOFF_MAX
            )
            try:
                await self._connect_once(ble_device)
            except Exception as err:  # noqa: BLE001 - log and retry
                _LOGGER.debug(
                    "Libre2 %s: connection attempt failed: %s",
                    self.sensor.serial,
                    type(err).__name__,
                )

    async def _connect_once(self, ble_device: BLEDevice) -> None:
        self._buffer = bytearray()
        # A fresh client each connection; never reuse one across reconnects.
        client = await establish_connection(
            client_class=BleakClientWithServiceCache,
            device=ble_device,
            name=self.sensor.serial,
            disconnected_callback=self._disconnected_callback,
            ble_device_callback=lambda: bluetooth.async_ble_device_from_address(
                self.hass, self.address, connectable=True
            )
            or ble_device,
        )
        self._client = client
        try:
            # Count first, and persist before writing: a count must never be
            # reused, even if HA stops midway. Skipping one is harmless.
            self.sensor.unlock_count += 1
            if self._on_unlock_count_changed is not None:
                self._on_unlock_count_changed(self.sensor.unlock_count)
            await client.write_gatt_char(
                WRITE_CHAR_UUID, self.sensor.unlock_payload(), response=True
            )
            await client.start_notify(NOTIFY_CHAR_UUID, self._notification_handler)
            if self._client is not client:
                raise BleakError("disconnected during login")
        except BaseException:  # including cancellation: never leak the link
            self._client = client
            await self._disconnect()
            raise
        self._connected = True
        self._start_watchdog()
        _LOGGER.debug("Libre2 %s: connected and subscribed", self.sensor.serial)

    def _disconnected_callback(self, client: BleakClient) -> None:
        if client is not self._client:
            return  # a client we already dropped
        _LOGGER.debug("Libre2 %s: disconnected", self.sensor.serial)
        self._client = None
        self._mark_disconnected()
        self._schedule_connect()

    @callback
    def _mark_disconnected(self) -> None:
        self._connected = False
        self.last_update_success = False
        self._buffer = bytearray()
        self._stop_watchdog()
        self._notify_listeners()

    # --- stale-data watchdog ---

    @callback
    def _stop_watchdog(self) -> None:
        if self._cancel_watchdog is not None:
            self._cancel_watchdog()
            self._cancel_watchdog = None

    @callback
    def _start_watchdog(self) -> None:
        self._stop_watchdog()
        self._cancel_watchdog = async_call_later(
            self.hass, STALE_PACKET_TIMEOUT, self._async_on_stale
        )

    async def _async_on_stale(self, _now: datetime) -> None:
        """The link is up but silent: never keep showing an old glucose value."""
        self._cancel_watchdog = None
        _LOGGER.debug("Libre2 %s: no valid packet, reconnecting", self.sensor.serial)
        self._mark_disconnected()
        await self._disconnect()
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
        except DecryptionError:
            # Keep the last good reading; the watchdog expires it if this persists.
            if not self._decrypt_warned:
                self._decrypt_warned = True
                _LOGGER.warning(
                    "Libre2 %s: could not decrypt a packet; if no readings appear, "
                    "check the sensor UID",
                    self.sensor.serial,
                )
            return

        self._backoff = 0.0
        self._start_watchdog()
        self.latest_packet = packet
        self.last_update_success = True
        self._notify_listeners()
