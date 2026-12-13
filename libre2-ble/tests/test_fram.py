"""FRAM decryption, calibration extraction, serial and info tests."""

import os

import pytest

from libre2_ble import (
    CalibrationInfo,
    FramError,
    decode_serial,
    decrypt_fram,
    extract_calibration,
    validate_sensor_info,
)

UID = bytes([0x2E, 0xA6, 0x11, 0x00, 0x00, 0xA4, 0x07, 0xE0])
PATCH_INFO = bytes([0x9D, 0x08, 0x30, 0x01, 0x5F, 0x00])


def test_decrypt_fram_is_self_inverse():
    # The per-block cipher is XOR, so applying decrypt twice returns the input.
    enc = os.urandom(344)
    once = decrypt_fram(UID, PATCH_INFO, enc)
    twice = decrypt_fram(UID, PATCH_INFO, once)
    assert twice == enc


def test_decrypt_fram_length_preserved():
    enc = os.urandom(344)
    assert len(decrypt_fram(UID, PATCH_INFO, enc)) == 344


def test_decrypt_fram_too_short_raises():
    with pytest.raises(FramError):
        decrypt_fram(UID, PATCH_INFO, os.urandom(100))


def test_decrypt_fram_eu_vs_us_differ():
    enc = os.urandom(344)
    eu = decrypt_fram(UID, PATCH_INFO, enc, us_sensor=False)
    us = decrypt_fram(UID, PATCH_INFO, enc, us_sensor=True)
    assert eu != us


def test_extract_calibration_reads_fields():
    # Craft a decrypted FRAM so i2 lands in a known place.
    fram = bytearray(344)
    # i1 = bits[2,0:3], i2 = bits[2,3:13] -> set byte 2 and 3
    # Put i1=5 (0b101) in low 3 bits, i2=0b0000000011=3 in next 10 bits.
    # value over bytes 2,3 (LE): i1 | (i2 << 3)
    v = 5 | (3 << 3)
    fram[2] = v & 0xFF
    fram[3] = (v >> 8) & 0xFF
    cal = extract_calibration(bytes(fram))
    assert cal.i1 == 5
    assert cal.i2 == 3


def test_extract_calibration_too_short_raises():
    with pytest.raises(FramError):
        extract_calibration(bytes(100))


def test_decode_serial_starts_with_zero_and_len_11():
    serial = decode_serial(bytes(8))
    assert serial.startswith("0")
    assert len(serial) == 11


def test_decode_serial_deterministic():
    uid = bytes([0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08])
    assert decode_serial(uid) == decode_serial(uid)
    assert len(decode_serial(uid)) == 11


def test_decode_serial_known_charset():
    # all chars must be from the Abbott base-32 alphabet
    alphabet = set("0123456789ACDEFGHJKLMNPQRTUVWXYZ")
    for _ in range(20):
        serial = decode_serial(os.urandom(8))
        assert set(serial) <= alphabet


def test_validate_sensor_info_vector():
    buf = bytearray(11)
    buf[9] = 0x07
    buf[10] = 0xE0
    assert validate_sensor_info(bytes(buf)) is True
    assert validate_sensor_info(bytes(10)) is False
    buf[10] = 0x00
    assert validate_sensor_info(bytes(buf)) is False
