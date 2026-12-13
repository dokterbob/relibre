"""BLE stream decrypt/encrypt round-trip and unlock-payload tests."""

import os

import pytest

from libre2_ble import DecryptionError, decrypt_ble, encrypt_ble, streaming_unlock_payload
from libre2_ble.stream import _build_keystream

UID = bytes([0x2E, 0xA6, 0x11, 0x00, 0x00, 0xA4, 0x07, 0xE0])
PATCH_INFO = bytes([0x9D, 0x08, 0x30, 0x01, 0x5F, 0x00])


def test_keystream_length_is_64():
    assert len(_build_keystream(UID, 0, 0)) == 64


def test_encrypt_decrypt_round_trip_zero_seed():
    body = bytearray(os.urandom(44))
    # CRC bytes get overwritten by encrypt_ble; value is irrelevant here.
    packet = encrypt_ble(UID, bytes(body), seed=(0x00, 0x00))
    assert len(packet) == 46
    decrypted = decrypt_ble(UID, packet)
    # First 42 bytes must survive the round trip exactly.
    assert decrypted[:42] == bytes(body[:42])


@pytest.mark.parametrize("seed", [(0, 0), (0x12, 0x34), (0xFF, 0xAB), (0x01, 0x00)])
def test_round_trip_various_seeds(seed):
    body = os.urandom(44)
    packet = encrypt_ble(UID, body, seed=seed)
    decrypted = decrypt_ble(UID, packet)
    assert decrypted[:42] == body[:42]


def test_round_trip_many_random_uids():
    for _ in range(50):
        uid = os.urandom(8)
        body = os.urandom(44)
        seed = (body[0], body[1])
        packet = encrypt_ble(uid, body, seed=seed)
        assert decrypt_ble(uid, packet)[:42] == body[:42]


def test_crc_mismatch_raises():
    body = os.urandom(44)
    packet = bytearray(encrypt_ble(UID, body, seed=(0, 0)))
    packet[10] ^= 0xFF  # corrupt one ciphertext byte
    with pytest.raises(DecryptionError):
        decrypt_ble(UID, bytes(packet))


def test_short_packet_raises():
    with pytest.raises(DecryptionError):
        decrypt_ble(UID, bytes(10))


def test_unlock_payload_shape_and_determinism():
    p1 = streaming_unlock_payload(UID, PATCH_INFO, 42, 0)
    p2 = streaming_unlock_payload(UID, PATCH_INFO, 42, 0)
    assert p1 == p2
    assert len(p1) == 12
    # First 4 bytes are LE(unlock_code + count).
    assert p1[:4] == bytes([42, 0, 0, 0])


def test_unlock_payload_changes_with_count():
    p0 = streaming_unlock_payload(UID, PATCH_INFO, 42, 0)
    p1 = streaming_unlock_payload(UID, PATCH_INFO, 42, 1)
    assert p0 != p1
    assert p1[:4] == bytes([43, 0, 0, 0])
