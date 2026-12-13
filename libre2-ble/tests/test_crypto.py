"""Crypto primitive tests, including known-answer vectors."""

import pytest

from libre2_ble import crc16, process_crypto
from libre2_ble.crypto import (
    KEY,
    SECRET,
    SUBCMD_ACTIVATE,
    SUBCMD_ENABLE_STREAMING,
    prepare_variables,
    u16hl,
    u16le,
    useful_function,
)


def test_constants():
    assert KEY == (0xA0C5, 0x6860, 0x0000, 0x14C6)
    assert SECRET == 0x1B6A
    assert SUBCMD_ACTIVATE == 0x1B
    assert SUBCMD_ENABLE_STREAMING == 0x1E


def test_u16_byte_order():
    # Swift UInt16(_ high, _ low) == (high<<8)|low
    assert u16hl(0x12, 0x34) == 0x1234
    # Swift UInt16(Data) little-endian
    assert u16le(0x34, 0x12) == 0x1234


def test_crc16_known_answer_vector():
    # From xDrip LibreUtilsTest.computeCRC16_knownTestVector:
    # computeCRC16(data, 0, 18) skips the first 2 bytes, i.e. crc16(data[2:18]) == 19459.
    data = bytes.fromhex("3e4991b48bcb1bd9d3c4c14a1f24c415deaba466")
    assert crc16(data[2:18]) == 19459


def test_crc16_deterministic_and_sensitive():
    a = bytes([0x10, 0x20, 0x30, 0x40])
    b = bytes([0x10, 0x20, 0x30, 0x41])
    assert crc16(a) == crc16(a)
    assert crc16(a) != crc16(b)


def test_process_crypto_is_deterministic():
    inp = [0x1234, 0x5678, 0x9ABC, 0xDEF0]
    assert process_crypto(inp) == process_crypto(list(inp))
    out = process_crypto(inp)
    assert len(out) == 4
    assert all(0 <= w <= 0xFFFF for w in out)


def test_useful_function_returns_4_bytes():
    uid = bytes([0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x00, 0xE0])
    out = useful_function(uid, SUBCMD_ACTIVATE, SECRET)
    assert isinstance(out, bytes) and len(out) == 4


def test_prepare_variables_s4_is_constant():
    uid = bytes(8)
    assert prepare_variables(uid, 0, 0)[3] == (0x241A ^ KEY[3])


def test_all_outputs_mask_to_16_bits():
    uid = bytes([0xFF] * 8)
    for w in process_crypto(prepare_variables(uid, 0xFFFF, 0xFFFF)):
        assert 0 <= w <= 0xFFFF
