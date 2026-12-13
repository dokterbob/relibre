"""libre2-ble — pure-Python FreeStyle Libre 2 BLE/NFC protocol library.

Ports the public, field-proven Libre 2 protocol from the GPLv3 projects DiaBLE,
xDrip+ and Juggluco. No Abbott server and no per-sensor activation secret are
involved: BLE per-packet decryption and FRAM decryption are pure functions of
the sensor UID + hardcoded constants.

Typical use (in a Home Assistant coordinator)::

    sensor = Libre2Sensor(uid=..., patch_info=..., unlock_code=42,
                          unlock_count=0, calibration=cal)
    sensor.unlock_count += 1               # before every login; persist it
    payload = sensor.unlock_payload()      # write to F001 *with response*
    ...                                    # subscribe NOTIFY_CHAR_UUID (F002)
    packet = sensor.decrypt_packet(notification_bytes)
    current = packet.current               # GlucoseReading
"""

from __future__ import annotations

from dataclasses import dataclass

from .crypto import (
    KEY,
    SECRET,
    SUBCMD_ACTIVATE,
    SUBCMD_ENABLE_STREAMING,
    SUBCMD_UNLOCK,
    crc16,
    process_crypto,
    useful_function,
)
from .fram import (
    FramError,
    decode_serial,
    decrypt_fram,
    extract_calibration,
    fram_checksums_valid,
    security_generation,
    sensor_state_from_fram,
    validate_sensor_info,
)
from .models import CalibrationInfo, GlucoseReading, Libre2Packet, SensorState
from .parser import parse_packet, read_bits, trend_rate_mgdl_per_min
from .stream import (
    DecryptionError,
    decrypt_ble,
    encrypt_ble,
    streaming_unlock_payload,
)

__version__ = "0.1.0"

# --- BLE GATT UUIDs (Abbott custom service, confirmed in docs/P0-confirmed-facts.md) ---
SERVICE_UUID = "0000fde3-0000-1000-8000-00805f9b34fb"
WRITE_CHAR_UUID = "0000f001-0000-1000-8000-00805f9b34fb"   # BLE login
NOTIFY_CHAR_UUID = "0000f002-0000-1000-8000-00805f9b34fb"  # composite raw data
SHORT_SERVICE_UUID = "fde3"

__all__ = [
    "__version__",
    "Libre2Sensor",
    "CalibrationInfo",
    "GlucoseReading",
    "Libre2Packet",
    "SensorState",
    "DecryptionError",
    "FramError",
    "SERVICE_UUID",
    "WRITE_CHAR_UUID",
    "NOTIFY_CHAR_UUID",
    "SHORT_SERVICE_UUID",
    "decrypt_ble",
    "encrypt_ble",
    "streaming_unlock_payload",
    "parse_packet",
    "trend_rate_mgdl_per_min",
    "read_bits",
    "crc16",
    "process_crypto",
    "useful_function",
    "decrypt_fram",
    "extract_calibration",
    "decode_serial",
    "fram_checksums_valid",
    "security_generation",
    "sensor_state_from_fram",
    "validate_sensor_info",
    "KEY",
    "SECRET",
    "SUBCMD_ACTIVATE",
    "SUBCMD_ENABLE_STREAMING",
    "SUBCMD_UNLOCK",
]


@dataclass
class Libre2Sensor:
    """High-level handle bundling the per-sensor secrets and operations.

    All four secret fields come from the one-time NFC streaming-enable step
    and belong in the HA config entry, never in logs or source:

    * ``uid``          — 8-byte sensor UID (bytes).
    * ``patch_info``   — 6-byte patchInfo (bytes).
    * ``unlock_code``  — 32-bit streaming unlock code chosen at enable (default 42).
    * ``unlock_count`` — last used login counter; increment before each login.
    * ``calibration``  — FRAM-derived ``i1``..``i6`` (None → raw values only).
    """

    uid: bytes
    patch_info: bytes
    unlock_code: int = 42
    unlock_count: int = 0
    calibration: CalibrationInfo | None = None
    us_sensor: bool = False

    def __post_init__(self) -> None:
        self.uid = bytes(self.uid)
        self.patch_info = bytes(self.patch_info)
        if len(self.uid) < 6:
            raise ValueError("uid must be at least 6 bytes")
        if len(self.patch_info) < 6:
            raise ValueError("patch_info must be at least 6 bytes")

    @property
    def serial(self) -> str:
        return decode_serial(self.uid, self.patch_info[2] >> 4)

    def unlock_payload(self) -> bytes:
        """Login payload for the current ``unlock_count`` (write to F001)."""
        return streaming_unlock_payload(
            self.uid, self.patch_info, self.unlock_code, self.unlock_count
        )

    def decrypt_packet(self, notification: bytes) -> Libre2Packet:
        """Decrypt one assembled BLE notification and parse it."""
        decrypted = decrypt_ble(self.uid, notification)
        return parse_packet(decrypted, self.calibration)

    def load_calibration_from_fram(self, encrypted_fram: bytes) -> CalibrationInfo:
        """Decrypt a FRAM image and store/return its calibration."""
        fram = decrypt_fram(self.uid, self.patch_info, encrypted_fram, self.us_sensor)
        self.calibration = extract_calibration(fram)
        return self.calibration
