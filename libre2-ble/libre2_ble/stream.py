"""Libre 2 BLE streaming: per-packet decryption and the login unlock payload.

Ported verbatim from DiaBLE ``Libre2.decryptBLE`` and
``Libre2.streamingUnlockPayload`` (GPLv3) and checked against vectors generated
with Juggluco's independent C++ implementation (tests/test_juggluco_vectors.py).
"""

from __future__ import annotations

from .crypto import (
    SECRET,
    SUBCMD_ACTIVATE,
    SUBCMD_ENABLE_STREAMING,
    crc16,
    prepare_variables,
    prepare_variables2,
    process_crypto,
    u16hl,
    u16le,
    useful_function,
)

# Expected sizes
ENCRYPTED_PACKET_LEN = 46   # 2-byte plaintext seed + 44-byte encrypted body
DECRYPTED_PACKET_LEN = 44


class DecryptionError(Exception):
    """Raised when a BLE packet fails to decrypt or its CRC does not match."""


def _build_keystream(uid: bytes, seed0: int, seed1: int) -> bytes:
    """64-byte keystream derived from the sensor UID and the 2-byte seed."""
    d = useful_function(uid, SUBCMD_ACTIVATE, SECRET)
    x = (u16hl(d[1], d[0]) ^ u16hl(d[3], d[2])) | 0x63
    y = u16hl(seed1, seed0) ^ 0x63  # DiaBLE: UInt16(data[1], data[0])
    ik = process_crypto(prepare_variables(uid, x, y))

    ks = bytearray()
    for _ in range(8):
        for word in ik:  # ik == [f4, f3, f2, f1]; emitted in that order, little-endian
            ks.append(word & 0xFF)
            ks.append((word >> 8) & 0xFF)
        ik = process_crypto(ik)
    return bytes(ks)


def decrypt_ble(uid: bytes, data: bytes) -> bytes:
    """Decrypt one assembled Libre 2 BLE notification.

    ``data`` is the full 46-byte packet (2-byte seed + 44-byte ciphertext).
    Returns the 44-byte plaintext; raises :class:`DecryptionError` on a bad
    length or CRC mismatch.
    """
    data = bytes(data)
    if len(data) != ENCRYPTED_PACKET_LEN:
        raise DecryptionError(
            f"BLE packet must be exactly {ENCRYPTED_PACKET_LEN} bytes, got {len(data)}"
        )

    ks = _build_keystream(uid, data[0], data[1])
    payload = data[2:]
    result = bytes(payload[i] ^ ks[i] for i in range(len(payload)))

    if crc16(result[:42]) != u16le(result[42], result[43]):
        raise DecryptionError("BLE CRC mismatch after decryption")
    return result


def encrypt_ble(uid: bytes, decrypted: bytes, seed: tuple[int, int] = (0, 0)) -> bytes:
    """Inverse of :func:`decrypt_ble`, for tests/simulation.

    Takes a 44-byte plaintext body, fixes its trailing CRC-16, applies the
    keystream for ``seed`` and returns the 46-byte encrypted packet. Because
    the cipher is an XOR stream, ``decrypt_ble(uid, encrypt_ble(uid, body))``
    round-trips exactly.
    """
    if len(decrypted) != DECRYPTED_PACKET_LEN:
        raise ValueError(f"decrypted body must be {DECRYPTED_PACKET_LEN} bytes")
    body = bytearray(decrypted)
    c = crc16(bytes(body[:42]))
    body[42] = c & 0xFF
    body[43] = (c >> 8) & 0xFF
    ks = _build_keystream(uid, seed[0], seed[1])
    enc = bytes(body[i] ^ ks[i] for i in range(DECRYPTED_PACKET_LEN))
    return bytes([seed[0] & 0xFF, seed[1] & 0xFF]) + enc


def streaming_unlock_payload(
    uid: bytes, patch_info: bytes, enable_time: int, unlock_count: int
) -> bytes:
    """12-byte payload written to the F001 (BLE login) characteristic on connect.

    ``enable_time`` is the 32-bit streaming unlock code chosen when streaming
    was enabled over NFC (DiaBLE names the parameter ``enableTime`` but passes
    ``streamingUnlockCode``). ``unlock_count`` must be incremented *before* each
    login, so the first login after enabling uses 1. ``patch_info`` is the value
    read when streaming was enabled, which can differ from later reads.
    The payload is written *with response*, before subscribing to F002.
    """
    # The counter is a UInt16 in both DiaBLE and Juggluco.
    time = (enable_time + (unlock_count & 0xFFFF)) & 0xFFFFFFFF
    b = [time & 0xFF, (time >> 8) & 0xFF, (time >> 16) & 0xFF, (time >> 24) & 0xFF]

    ad = useful_function(uid, SUBCMD_ACTIVATE, SECRET)
    ed = useful_function(
        uid,
        SUBCMD_ENABLE_STREAMING,
        (enable_time & 0xFFFF) ^ u16hl(patch_info[5], patch_info[4]),
    )

    t11 = u16hl(ed[1], ed[0]) ^ u16hl(b[3], b[2])
    t12 = u16hl(ad[1], ad[0])
    t13 = u16hl(ed[3], ed[2]) ^ u16hl(b[1], b[0])
    t14 = u16hl(ad[3], ad[2])

    t2 = process_crypto(prepare_variables2(uid, t11, t12, t13, t14))

    t31 = crc16(bytes([0xC1, 0xC4, 0xC3, 0xC0, 0xD4, 0xE1, 0xE7, 0xBA,
                       t2[0] & 0xFF, (t2[0] >> 8) & 0xFF]))
    t32 = crc16(bytes([t2[1] & 0xFF, (t2[1] >> 8) & 0xFF,
                       t2[2] & 0xFF, (t2[2] >> 8) & 0xFF,
                       t2[3] & 0xFF, (t2[3] >> 8) & 0xFF]))
    t33 = crc16(bytes([ad[0], ad[1], ad[2], ad[3], ed[0], ed[1]]))
    t34 = crc16(bytes([ed[2], ed[3], b[0], b[1], b[2], b[3]]))

    t4 = process_crypto(prepare_variables2(uid, t31, t32, t33, t34))

    res = bytearray()
    for word in t4:
        res.append(word & 0xFF)
        res.append((word >> 8) & 0xFF)

    return bytes([b[0], b[1], b[2], b[3]]) + bytes(res)
