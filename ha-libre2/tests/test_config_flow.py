"""Config-flow tests for the Libre 2 integration."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from homeassistant.config_entries import SOURCE_BLUETOOTH, SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.libre2.const import DOMAIN

from .common import ADDRESS, PATCH_INFO, UID, VALID_USER_INPUT, build_encrypted_fram


@pytest.fixture(autouse=True)
def _no_setup():
    """Don't actually start the BLE device during config-flow tests."""
    with patch(
        "custom_components.libre2.async_setup_entry", return_value=True
    ):
        yield


async def test_user_flow_success(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result2 = await hass.config_entries.flow.async_configure(
        result["flow_id"], dict(VALID_USER_INPUT)
    )
    assert result2["type"] is FlowResultType.CREATE_ENTRY
    data = result2["data"]
    assert data["uid"] == UID.hex()
    assert data["patch_info"] == PATCH_INFO.hex()
    assert data["unlock_code"] == 42
    assert data["unlock_count"] == 0
    assert data["address"] == ADDRESS.upper()
    assert data["calibration"] is None


async def test_user_flow_with_fram_extracts_calibration(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    enc_fram = build_encrypted_fram(UID, PATCH_INFO, i2=300)
    user_input = dict(VALID_USER_INPUT)
    user_input["fram"] = enc_fram.hex()

    result2 = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input
    )
    assert result2["type"] is FlowResultType.CREATE_ENTRY
    assert result2["data"]["calibration"]["i2"] == 300


async def test_user_flow_invalid_uid(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    bad = dict(VALID_USER_INPUT)
    bad["uid"] = "2ea6"  # too short
    result2 = await hass.config_entries.flow.async_configure(result["flow_id"], bad)
    assert result2["type"] is FlowResultType.FORM
    assert result2["errors"]


async def test_user_flow_invalid_hex(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    bad = dict(VALID_USER_INPUT)
    bad["uid"] = "zzzz"
    result2 = await hass.config_entries.flow.async_configure(result["flow_id"], bad)
    assert result2["type"] is FlowResultType.FORM
    assert result2["errors"]


async def test_duplicate_aborts(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, unique_id=ADDRESS.upper())
    entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result2 = await hass.config_entries.flow.async_configure(
        result["flow_id"], dict(VALID_USER_INPUT)
    )
    assert result2["type"] is FlowResultType.ABORT
    assert result2["reason"] == "already_configured"


async def test_bluetooth_discovery_leads_to_user_form(hass: HomeAssistant) -> None:
    from custom_components.libre2.config_flow import Libre2ConfigFlow

    flow = Libre2ConfigFlow()
    flow.hass = hass
    flow.context = {"source": SOURCE_BLUETOOTH}
    info = SimpleNamespace(address=ADDRESS, name="Libre2 sensor")
    result = await flow.async_step_bluetooth(info)  # type: ignore[arg-type]
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert flow._discovered_address == ADDRESS
