"""FRAM decryption, calibration extraction, serial and state helpers.

Used for offline validation and for extracting the per-sensor calibration
(``i1``..``i6``) needed to convert raw BLE glucose to mg/dL. Ported from DiaBLE
``decryptFRAM`` / ``Libre`` FRAM parsing and xDrip ``LibreUtils`` (GPLv3).
"""

from __future__ import annotations

from .crypto import crc16, prepare_variables, process_crypto, u16hl, u16le
from .models import CalibrationInfo, SensorState
from .parser import read_bits

FRAM_BLOCKS = 43
FRAM_MIN_LEN = FRAM_BLOCKS * 8  # 344 bytes
_FRAM_REGIONS = ((0, 24), (24, 320), (320, 344))  # each starts with its CRC-16

# Base-32 alphabet used by Abbott serial-number encoding (xDrip decodeSerialNumber).
_SERIAL_ALPHABET = "0123456789ACDEFGHJKLMNPQRTUVWXYZ"


class FramError(Exception):
    """Raised on malformed FRAM input."""


def _get_arg(block: int, patch_info: bytes, us_sensor: bool) -> int:
    base = u16hl(patch_info[5], patch_info[4])
    if us_sensor:
        # Libre US 14-day: fixed value for header/footer blocks.
        if block < 3 or block >= 40:
            return 0xCADC
        return base
    # Libre 2 (EU, incl. .nl):
    return base ^ 0x44


def decrypt_fram(
    uid: bytes, patch_info: bytes, data: bytes, us_sensor: bool = False
) -> bytes:
    """Decrypt the 43×8-byte Libre 2 FRAM image. Inverse XOR stream per block."""
    data = bytes(data)
    if len(data) < FRAM_MIN_LEN:
        raise FramError(f"FRAM too short: {len(data)} bytes (need {FRAM_MIN_LEN})")

    out = bytearray()
    for i in range(FRAM_BLOCKS):
        block_key = process_crypto(
            prepare_variables(uid, i, _get_arg(i, patch_info, us_sensor))
        )
        base = i * 8
        for j in range(4):
            out.append(data[base + j * 2] ^ (block_key[j] & 0xFF))
            out.append(data[base + j * 2 + 1] ^ ((block_key[j] >> 8) & 0xFF))
    return bytes(out)


def fram_checksums_valid(fram: bytes) -> bool:
    """Check the header, body and footer CRCs of a *decrypted* FRAM image."""
    return len(fram) >= FRAM_MIN_LEN and all(
        crc16(fram[start + 2 : end]) == u16le(fram[start], fram[start + 1])
        for start, end in _FRAM_REGIONS
    )


def extract_calibration(fram: bytes) -> CalibrationInfo:
    """Read the ``i1``..``i6`` factory calibration from a *decrypted* FRAM image.

    Raises :class:`FramError` if any FRAM checksum fails. A wrong UID or
    patchInfo decrypts to noise, and noise would otherwise be accepted as a
    calibration and yield plausible-looking but wrong glucose values.
    """
    if len(fram) < FRAM_MIN_LEN:
        raise FramError(f"FRAM too short: {len(fram)} bytes (need {FRAM_MIN_LEN})")
    if not fram_checksums_valid(fram):
        raise FramError("FRAM checksum mismatch (wrong UID, patchInfo or dump)")

    i1 = read_bits(fram, 2, 0, 3)
    i2 = read_bits(fram, 2, 3, 0xA)
    i3 = read_bits(fram, 0x150, 0, 8)
    i4 = read_bits(fram, 0x150, 8, 0xE)
    negative_i3 = read_bits(fram, 0x150, 0x21, 1) != 0
    i5 = read_bits(fram, 0x150, 0x28, 0xC) << 2
    i6 = read_bits(fram, 0x150, 0x34, 0xC) << 2
    return CalibrationInfo(
        i1=i1, i2=i2, i3=(-i3 if negative_i3 else i3), i4=i4, i5=i5, i6=i6
    )


def sensor_state_from_fram(fram: bytes) -> SensorState:
    """Sensor lifecycle state from the decrypted FRAM header (byte 4).

    Note: the exact offset is reference-sourced and should be re-confirmed on a
    live sensor (P4). For BLE-only operation the state is usually inferred from
    the presence of valid packets instead.
    """
    if len(fram) < 5:
        return SensorState.UNKNOWN
    return SensorState.from_byte(fram[4])


def security_generation(patch_info: bytes) -> int:
    """Security generation from patchInfo byte 2 (Juggluco, DiaBLE); 0 = unknown.

    Only generation 1 uses the BLE login and cipher implemented here.
    """
    family, variant = patch_info[2] >> 4, patch_info[2] & 0x0F
    if family == 3:
        return 1 if variant < 9 else 2
    if family == 7:
        return 1 if variant < 4 else 2
    return 0


def decode_serial(uid: bytes, family: int = 0) -> str:
    """Decode the 11-character sensor serial from the 8-byte UID.

    The first character is the sensor family (``patch_info[2] >> 4``, 3 for
    Libre 2); the rest is xDrip's ``decodeSerialNumber`` encoding.
    """
    if len(uid) < 6:
        raise ValueError("UID must be at least 6 bytes")
    short = [uid[5], uid[4], uid[3], uid[2], uid[1], uid[0], 0, 0]
    bits = "".join(f"{b:08b}" for b in short)
    serial = str(family)
    for i in range(10):
        chunk = bits[5 * i : 5 * i + 5]
        serial += _SERIAL_ALPHABET[int(chunk, 2)]
    return serial


def validate_sensor_info(info_buffer: bytes) -> bool:
    """Manufacturer-bytes sanity check (xDrip ``LibreUtils.validatePatchInfo``).

    NOTE: ``info_buffer`` here is the longer NFC system-info buffer (>= 11 bytes),
    NOT the 6-byte ``patchInfo`` used elsewhere in this library. Kept for
    reference-equivalence with xDrip's test vector; not used on the BLE path.
    """
    return (
        len(info_buffer) >= 11
        and info_buffer[9] == 0x07
        and info_buffer[10] == 0xE0
    )
