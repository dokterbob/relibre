"""Config flow for the FreeStyle Libre 2 (BLE) integration."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers import config_validation as cv

from libre2_ble import CalibrationInfo, Libre2Sensor, decrypt_fram, extract_calibration

from .const import (
    CONF_ADDRESS,
    CONF_CALIBRATION,
    CONF_HIGH_THRESHOLD,
    CONF_LOW_THRESHOLD,
    CONF_NAME,
    CONF_PATCH_INFO,
    CONF_UID,
    CONF_UNLOCK_CODE,
    CONF_UNLOCK_COUNT,
    CONF_US_SENSOR,
    DEFAULT_HIGH_THRESHOLD,
    DEFAULT_LOW_THRESHOLD,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)


def _clean_hex(value: str) -> str:
    return value.replace(" ", "").replace(":", "").replace("0x", "").strip().lower()


def _validate_user_input(data: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """Validate and normalize the user-entered secrets. Returns (entry_data, errors)."""
    errors: dict[str, str] = {}
    entry: dict[str, Any] = {}

    uid_hex = _clean_hex(data[CONF_UID])
    patch_hex = _clean_hex(data[CONF_PATCH_INFO])
    try:
        uid = bytes.fromhex(uid_hex)
        patch_info = bytes.fromhex(patch_hex)
    except ValueError:
        errors["base"] = "invalid_hex"
        return entry, errors

    if len(uid) < 8:
        errors[CONF_UID] = "invalid_uid"
    if len(patch_info) < 6:
        errors[CONF_PATCH_INFO] = "invalid_patch_info"
    if errors:
        return entry, errors

    calibration: dict[str, int] | None = None
    fram_hex = _clean_hex(data.get("fram", "") or "")
    if fram_hex:
        try:
            enc = bytes.fromhex(fram_hex)
            fram = decrypt_fram(uid, patch_info, enc, bool(data.get(CONF_US_SENSOR)))
            cal = extract_calibration(fram)
            if cal.i2 == 0:
                errors["fram"] = "invalid_fram"
                return entry, errors
            calibration = {
                "i1": cal.i1, "i2": cal.i2, "i3": cal.i3,
                "i4": cal.i4, "i5": cal.i5, "i6": cal.i6,
            }
        except Exception:  # noqa: BLE001
            errors["fram"] = "invalid_fram"
            return entry, errors

    # Final construct-time validation.
    try:
        Libre2Sensor(
            uid=uid,
            patch_info=patch_info,
            unlock_code=int(data[CONF_UNLOCK_CODE]),
            unlock_count=int(data[CONF_UNLOCK_COUNT]),
            calibration=CalibrationInfo(**calibration) if calibration else None,
        )
    except (ValueError, KeyError):
        errors["base"] = "invalid_values"
        return entry, errors

    entry = {
        CONF_ADDRESS: data[CONF_ADDRESS].upper(),
        CONF_NAME: data.get(CONF_NAME) or f"Libre 2 {data[CONF_ADDRESS][-5:]}",
        CONF_UID: uid.hex(),
        CONF_PATCH_INFO: patch_info.hex(),
        CONF_UNLOCK_CODE: int(data[CONF_UNLOCK_CODE]),
        CONF_UNLOCK_COUNT: int(data[CONF_UNLOCK_COUNT]),
        CONF_US_SENSOR: bool(data.get(CONF_US_SENSOR, False)),
        CONF_CALIBRATION: calibration,
    }
    return entry, errors


class Libre2ConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Libre 2."""

    VERSION = 1

    def __init__(self) -> None:
        self._discovered_address: str | None = None

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle a Bluetooth discovery."""
        await self.async_set_unique_id(discovery_info.address)
        self._abort_if_unique_id_configured()
        self._discovered_address = discovery_info.address
        self.context["title_placeholders"] = {"name": discovery_info.name or discovery_info.address}
        return await self.async_step_user()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Collect the per-sensor secrets (from the one-time Juggluco enable)."""
        errors: dict[str, str] = {}

        if user_input is not None:
            if self._discovered_address:
                user_input[CONF_ADDRESS] = self._discovered_address
            entry_data, errors = _validate_user_input(user_input)
            if not errors:
                address = entry_data[CONF_ADDRESS]
                await self.async_set_unique_id(address, raise_on_progress=False)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=entry_data[CONF_NAME], data=entry_data
                )

        schema: dict[Any, Any] = {}
        if not self._discovered_address:
            schema[vol.Required(CONF_ADDRESS)] = str
        schema.update(
            {
                vol.Optional(CONF_NAME): str,
                vol.Required(CONF_UID): str,
                vol.Required(CONF_PATCH_INFO): str,
                vol.Required(CONF_UNLOCK_CODE, default=42): cv.positive_int,
                vol.Required(CONF_UNLOCK_COUNT, default=0): cv.positive_int,
                vol.Optional("fram"): str,
                vol.Optional(CONF_US_SENSOR, default=False): bool,
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(schema),
            errors=errors,
            description_placeholders={
                "address": self._discovered_address or "(enter the BLE MAC)"
            },
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return Libre2OptionsFlow()


class Libre2OptionsFlow(OptionsFlow):
    """Low/high glucose alarm thresholds."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        opts = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_LOW_THRESHOLD,
                    default=opts.get(CONF_LOW_THRESHOLD, DEFAULT_LOW_THRESHOLD),
                ): cv.positive_int,
                vol.Optional(
                    CONF_HIGH_THRESHOLD,
                    default=opts.get(CONF_HIGH_THRESHOLD, DEFAULT_HIGH_THRESHOLD),
                ): cv.positive_int,
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
