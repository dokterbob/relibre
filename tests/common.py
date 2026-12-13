"""Shared test helpers."""

from __future__ import annotations

from libre2_ble import crc16, encrypt_ble
from libre2_ble.fram import decrypt_fram

ADDRESS = "C8:7B:12:34:56:78"
UID = bytes.fromhex("2ea6110000a407e0")
PATCH_INFO = bytes.fromhex("9d0830015f00")

VALID_USER_INPUT = {
    "address": ADDRESS,
    "name": "Cat sensor",
    "uid": UID.hex(),
    "patch_info": PATCH_INFO.hex(),
    "unlock_code": 42,
    "unlock_count": 0,
}


def build_encrypted_fram(uid: bytes, patch_info: bytes, i2: int = 300) -> bytes:
    """Return an *encrypted* 344-byte FRAM that decrypts to a known i2.

    decrypt_fram is an XOR stream (self-inverse), so applying it to a crafted
    plaintext yields ciphertext that decrypts back to that plaintext.
    """
    plain = bytearray(344)
    value = (i2 << 3) & 0xFFFF  # i1=0, i2 in bits[2,3:13]
    plain[2] = value & 0xFF
    plain[3] = (value >> 8) & 0xFF
    # i4 at bits[0x150,8,0xe]; set a nonzero i4 so i4 != i3 for factory_glucose
    plain[0x150 + 1] = 0x10
    for start, end in ((0, 24), (24, 320), (320, 344)):
        plain[start : start + 2] = crc16(bytes(plain[start + 2 : end])).to_bytes(2, "little")
    return decrypt_fram(uid, patch_info, bytes(plain))


def build_packet_chunks(uid: bytes, raw_glucose: int = 1500, wear: int = 1000):
    """Build an encrypted 46-byte packet and split it into 20/18/8 notifications."""
    body = bytearray(44)
    for i in range(10):
        off = i * 4
        word = (raw_glucose & 0x3FFF) | ((7000 >> 2) << 14) | ((100 >> 2) << 26)
        body[off : off + 4] = word.to_bytes(4, "little")
    body[40:42] = (wear).to_bytes(2, "little")
    packet = encrypt_ble(uid, bytes(body), seed=(0x11, 0x22))
    assert len(packet) == 46
    return [packet[:20], packet[20:38], packet[38:46]]
