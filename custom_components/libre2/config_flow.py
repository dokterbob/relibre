"""Config flow for the FreeStyle Libre 2 (BLE) integration."""

from __future__ import annotations

import re
from typing import Any

import voluptuous as vol
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.helpers import config_validation as cv

from libre2_ble import FramError, decrypt_fram, extract_calibration, security_generation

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
    DEFAULT_HIGH_THRESHOLD,
    DEFAULT_LOW_THRESHOLD,
    DOMAIN,
)

# Form-only fields: used once to derive the calibration, never stored.
CONF_FRAM = "fram"
CONF_FRAM_PATCH_INFO = "fram_patch_info"

_MAC = re.compile(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}")


def _parse_hex(value: str) -> bytes | None:
    try:
        return bytes.fromhex(re.sub(r"0x|[\s:]", "", value.lower()))
    except ValueError:
        return None


def _validate(data: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """Validate the entered values. Returns (entry_data, errors)."""
    errors: dict[str, str] = {}
    address = data[CONF_ADDRESS].strip().upper().replace("-", ":")
    if not _MAC.fullmatch(address):
        errors[CONF_ADDRESS] = "invalid_address"

    # An ISO 15693 UID ends in E0 in this byte order; also catches reversed input.
    uid = _parse_hex(data[CONF_UID])
    if uid is None or len(uid) != 8 or uid[7] != 0xE0:
        errors[CONF_UID] = "invalid_uid"

    patch_info = _parse_hex(data[CONF_PATCH_INFO])
    if patch_info is None or len(patch_info) != 6:
        errors[CONF_PATCH_INFO] = "invalid_patch_info"
    elif security_generation(patch_info) != 1:
        errors[CONF_PATCH_INFO] = "unsupported_sensor"

    if not 0 <= data[CONF_UNLOCK_CODE] <= 0xFFFFFFFF:
        errors[CONF_UNLOCK_CODE] = "invalid_unlock_code"
    if not 0 <= data[CONF_UNLOCK_COUNT] < 0xFFFF:
        errors[CONF_UNLOCK_COUNT] = "invalid_unlock_count"
    if errors:
        return {}, errors

    calibration: dict[str, int] | None = None
    if fram_hex := data.get(CONF_FRAM):
        # patchInfo can change after streaming was enabled; a dump decrypts with
        # the value read alongside it.
        fram_patch = _parse_hex(data.get(CONF_FRAM_PATCH_INFO) or patch_info.hex())
        encrypted = _parse_hex(fram_hex)
        if fram_patch is None or len(fram_patch) != 6:
            return {}, {CONF_FRAM_PATCH_INFO: "invalid_patch_info"}
        try:
            if encrypted is None or len(encrypted) != 344:
                raise FramError("bad length")
            cal = extract_calibration(decrypt_fram(uid, fram_patch, encrypted))
        except FramError:
            return {}, {CONF_FRAM: "invalid_fram"}
        if cal.i2 == 0 or cal.i3 == cal.i4:
            return {}, {CONF_FRAM: "invalid_fram"}
        calibration = {f"i{n}": getattr(cal, f"i{n}") for n in range(1, 7)}

    return {
        CONF_ADDRESS: address,
        CONF_NAME: data.get(CONF_NAME) or "Libre 2",
        CONF_UID: uid.hex(),
        CONF_PATCH_INFO: patch_info.hex(),
        CONF_UNLOCK_CODE: data[CONF_UNLOCK_CODE],
        CONF_UNLOCK_COUNT: data[CONF_UNLOCK_COUNT],
        CONF_CALIBRATION: calibration,
    }, {}


def _sensor_fields() -> dict[Any, Any]:
    return {
        vol.Optional(CONF_NAME): str,
        vol.Required(CONF_UID): str,
        vol.Required(CONF_PATCH_INFO): str,
        vol.Required(CONF_UNLOCK_CODE, default=42): cv.positive_int,
        vol.Required(CONF_UNLOCK_COUNT, default=0): cv.positive_int,
        vol.Optional(CONF_FRAM): str,
        vol.Optional(CONF_FRAM_PATCH_INFO): str,
    }


class Libre2ConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Libre 2."""

    VERSION = 1

    def __init__(self) -> None:
        self._address: str | None = None

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle a Bluetooth discovery."""
        await self.async_set_unique_id(discovery_info.address)
        self._abort_if_unique_id_configured()
        self._address = discovery_info.address
        self.context["title_placeholders"] = {
            "name": discovery_info.name or discovery_info.address
        }
        return await self.async_step_user()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Collect the per-sensor values."""
        errors: dict[str, str] = {}
        if user_input is not None:
            if self._address:
                user_input = {**user_input, CONF_ADDRESS: self._address}
            entry_data, errors = _validate(user_input)
            if not errors:
                await self.async_set_unique_id(
                    entry_data[CONF_ADDRESS], raise_on_progress=False
                )
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=entry_data[CONF_NAME], data=entry_data
                )

        fields = _sensor_fields()
        if not self._address:
            fields = {vol.Required(CONF_ADDRESS): str, **fields}
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(fields), user_input or {}
            ),
            errors=errors,
            description_placeholders={"address": self._address or "-"},
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Correct values, raise the unlock count, or add a FRAM dump later."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data, errors = _validate(
                {**user_input, CONF_ADDRESS: entry.data[CONF_ADDRESS]}
            )
            if not errors:
                if data[CONF_UID] == entry.data[CONF_UID]:
                    data[CONF_CALIBRATION] = (
                        data[CONF_CALIBRATION] or entry.data[CONF_CALIBRATION]
                    )
                login = (CONF_UID, CONF_PATCH_INFO, CONF_UNLOCK_CODE)
                if all(data[key] == entry.data[key] for key in login):
                    # The live connection may have moved on while the form was open.
                    data[CONF_UNLOCK_COUNT] = max(
                        data[CONF_UNLOCK_COUNT], entry.data[CONF_UNLOCK_COUNT]
                    )
                return self.async_update_reload_and_abort(
                    entry, data=data, title=data[CONF_NAME]
                )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(_sensor_fields()), user_input or entry.data
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return Libre2OptionsFlow()


class Libre2OptionsFlow(OptionsFlowWithReload):
    """Low/high glucose alarm thresholds."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            if user_input[CONF_LOW_THRESHOLD] < user_input[CONF_HIGH_THRESHOLD]:
                return self.async_create_entry(title="", data=user_input)
            errors["base"] = "low_not_below_high"

        opts = user_input or self.config_entry.options
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_LOW_THRESHOLD,
                    default=opts.get(CONF_LOW_THRESHOLD, DEFAULT_LOW_THRESHOLD),
                ): cv.positive_int,
                vol.Required(
                    CONF_HIGH_THRESHOLD,
                    default=opts.get(CONF_HIGH_THRESHOLD, DEFAULT_HIGH_THRESHOLD),
                ): cv.positive_int,
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
