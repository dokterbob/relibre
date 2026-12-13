"""Diagnostics must help with a bug report without identifying the sensor."""

from __future__ import annotations

import json

from custom_components.libre2.diagnostics import async_get_config_entry_diagnostics

from .common import ADDRESS, PATCH_INFO, UID
from .test_init import ENTRY_DATA, ble, feed, setup  # noqa: F401 - fixtures


async def test_before_the_first_packet(hass, setup) -> None:  # noqa: F811
    data = await async_get_config_entry_diagnostics(hass, setup)
    assert data["available"] is False
    assert data["received_packet"] is False
    assert data["has_calibration"] is True
    assert data["security_generation"] == 1


async def test_no_secrets_or_readings(hass, setup) -> None:  # noqa: F811
    device = setup.runtime_data
    feed(device, raw_glucose=1500)
    data = await async_get_config_entry_diagnostics(hass, setup)
    assert data["available"] is True
    assert data["current_reading_has_mgdl"] is True
    text = json.dumps(data).lower()
    reading = device.latest_packet.current
    for secret in (
        UID.hex(), PATCH_INFO.hex(), ADDRESS, device.sensor.serial, ENTRY_DATA["name"],
        str(ENTRY_DATA["unlock_code"]), str(ENTRY_DATA["calibration"]["i4"]),
        str(reading.raw_glucose), str(reading.value_mgdl),
    ):
        assert secret.lower() not in text
