"""Setup, connection-lifecycle, decrypt-plumbing and reconnect tests."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.libre2.const import (
    CONF_ADDRESS,
    CONF_CALIBRATION,
    CONF_NAME,
    CONF_PATCH_INFO,
    CONF_UID,
    CONF_UNLOCK_CODE,
    CONF_UNLOCK_COUNT,
    CONF_US_SENSOR,
    DOMAIN,
)

from .common import ADDRESS, PATCH_INFO, UID, build_packet_chunks

ENTRY_DATA = {
    CONF_ADDRESS: ADDRESS.upper(),
    CONF_NAME: "Cat sensor",
    CONF_UID: UID.hex(),
    CONF_PATCH_INFO: PATCH_INFO.hex(),
    CONF_UNLOCK_CODE: 42,
    CONF_UNLOCK_COUNT: 0,
    CONF_US_SENSOR: False,
    CONF_CALIBRATION: {"i1": 0, "i2": 300, "i3": 0, "i4": 4096, "i5": 0, "i6": 6000},
}


class FakeClient:
    """Minimal BleakClient stand-in that captures the notify handler."""

    def __init__(self) -> None:
        self.is_connected = True
        self.handler = None
        self.written: list = []

    async def write_gatt_char(self, char, data, response=False):
        self.written.append((char, bytes(data), response))

    async def start_notify(self, char, handler):
        self.handler = handler

    async def stop_notify(self, char):
        pass

    async def disconnect(self):
        self.is_connected = False


@pytest.fixture
def mock_ble():
    """Patch out all real Bluetooth, returning the FakeClient in use."""
    client = FakeClient()
    with (
        patch(
            "custom_components.libre2.device.establish_connection",
            new=AsyncMock(return_value=client),
        ) as est,
        patch(
            "custom_components.libre2.device.bluetooth.async_ble_device_from_address",
            return_value=MagicMock(name="BLEDevice"),
        ),
        patch(
            "custom_components.libre2.device.bluetooth.async_register_callback",
            return_value=MagicMock(name="cancel"),
        ),
    ):
        yield client, est


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id=ADDRESS.upper(), data=ENTRY_DATA
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_setup_connects_writes_unlock_and_subscribes(
    hass: HomeAssistant, mock_ble
) -> None:
    client, est = mock_ble
    entry = await _setup(hass)
    device = entry.runtime_data

    assert device._connected is True
    # The login/unlock payload was written to the F001 characteristic.
    assert len(client.written) == 1
    char, payload, response = client.written[0]
    assert char.endswith("f001-0000-1000-8000-00805f9b34fb")
    assert len(payload) == 12
    assert response is False
    # And the notify subscription is active.
    assert client.handler is not None


async def test_unlock_count_persisted_after_connect(
    hass: HomeAssistant, mock_ble
) -> None:
    entry = await _setup(hass)
    # Started at 0; incremented and persisted to the config entry on connect.
    assert entry.data[CONF_UNLOCK_COUNT] == 1


async def test_decrypt_plumbing_updates_state(
    hass: HomeAssistant, mock_ble
) -> None:
    client, _ = mock_ble
    entry = await _setup(hass)
    device = entry.runtime_data

    # Feed the three BLE notification chunks (20 + 18 + 8 bytes).
    for chunk in build_packet_chunks(UID, raw_glucose=1500, wear=1000):
        device._notification_handler(MagicMock(), bytearray(chunk))

    assert device.latest_packet is not None
    assert device.last_update_success is True
    current = device.latest_packet.current
    assert current.raw_glucose == 1500
    assert current.value_mgdl is not None  # calibration present

    # A sensor entity reflects the value.
    states = [
        s for s in hass.states.async_all("sensor") if s.state not in ("unknown", "unavailable")
    ]
    assert states, "expected at least one sensor to have a numeric state"


async def test_partial_buffer_resets_on_new_20_byte_chunk(
    hass: HomeAssistant, mock_ble
) -> None:
    entry = await _setup(hass)
    device = entry.runtime_data
    chunks = build_packet_chunks(UID, raw_glucose=1234, wear=800)
    # Send a stray 20-byte start, then the full packet: the stray must not corrupt.
    device._notification_handler(MagicMock(), bytearray(chunks[0]))
    for chunk in chunks:  # full packet starts with a 20-byte chunk -> buffer resets
        device._notification_handler(MagicMock(), bytearray(chunk))
    assert device.latest_packet is not None
    assert device.latest_packet.current.raw_glucose == 1234


async def test_reconnects_after_disconnect(hass: HomeAssistant, mock_ble) -> None:
    client, est = mock_ble
    entry = await _setup(hass)
    device = entry.runtime_data
    assert est.await_count == 1

    # Under HA's eager task execution the reconnect runs promptly; either way,
    # after settling a fresh connection attempt must have been made.
    device._disconnected_callback(None)
    await hass.async_block_till_done()
    assert est.await_count >= 2  # fresh establish_connection, never a reused client
    assert device._connected is True


async def test_unload(hass: HomeAssistant, mock_ble) -> None:
    entry = await _setup(hass)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
