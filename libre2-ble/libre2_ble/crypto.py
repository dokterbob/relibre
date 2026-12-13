"""Core Libre 2 crypto primitives.

Ported verbatim from the GPLv3 reference implementation in DiaBLE
(``DiaBLE/Libre2.swift``, ``DiaBLE/Libre.swift``, ``DiaBLE/Extensions.swift``)
and checked against Juggluco's C++ implementation; the CRC also matches xDrip+
(``LibreUtils.java``). All arithmetic is modulo 2**16 on 16-bit words unless noted.

Byte-order note (confirmed against ``DiaBLE/Extensions.swift``):
  * Swift ``UInt16(_ high: UInt8, _ low: UInt8)`` == ``(high << 8) | low``
    → :func:`u16hl` (the FIRST argument is the HIGH byte).
  * Swift ``UInt16(Data)`` is little-endian → :func:`u16le`.
"""

from __future__ import annotations

from ._tables import CRC16_TABLE

# --- confirmed constants (see docs/P0-confirmed-facts.md) ---
KEY: tuple[int, int, int, int] = (0xA0C5, 0x6860, 0x0000, 0x14C6)
SECRET: int = 0x1B6A

# NFC subcommand raw values (DiaBLE Sensor.Subcommand)
SUBCMD_UNLOCK: int = 0x1A
SUBCMD_ACTIVATE: int = 0x1B
SUBCMD_ENABLE_STREAMING: int = 0x1E

_M16 = 0xFFFF


def u16hl(high: int, low: int) -> int:
    """Swift ``UInt16(_ high, _ low)`` = ``(high << 8) | low``."""
    return ((high << 8) | low) & _M16


def u16le(b0: int, b1: int) -> int:
    """Swift ``UInt16(Data)`` little-endian = ``b0 | (b1 << 8)``."""
    return (b0 | (b1 << 8)) & _M16


def prepare_variables(uid: bytes, x: int, y: int) -> list[int]:
    s1 = (u16hl(uid[5], uid[4]) + x + y) & _M16
    s2 = (u16hl(uid[3], uid[2]) + KEY[2]) & _M16
    s3 = (u16hl(uid[1], uid[0]) + x * 2) & _M16
    s4 = 0x241A ^ KEY[3]
    return [s1, s2, s3, s4]


def prepare_variables2(uid: bytes, i1: int, i2: int, i3: int, i4: int) -> list[int]:
    s1 = (u16hl(uid[5], uid[4]) + i1) & _M16
    s2 = (u16hl(uid[3], uid[2]) + i2) & _M16
    s3 = (u16hl(uid[1], uid[0]) + i3 + KEY[2]) & _M16
    s4 = (i4 + KEY[3]) & _M16
    return [s1, s2, s3, s4]


def _op(value: int) -> int:
    # Shift right by 2; XOR key[1] if last bit set, key[0] if second-last set.
    res = value >> 2
    if value & 1:
        res ^= KEY[1]
    if value & 2:
        res ^= KEY[0]
    return res & _M16


def process_crypto(data: list[int]) -> list[int]:
    r0 = _op(data[0]) ^ data[3]
    r1 = _op(r0) ^ data[2]
    r2 = _op(r1) ^ data[1]
    r3 = _op(r2) ^ data[0]
    r4 = _op(r3)
    r5 = _op(r4 ^ r0)
    r6 = _op(r5 ^ r1)
    r7 = _op(r6 ^ r2)

    f1 = (r0 ^ r4) & _M16
    f2 = (r1 ^ r5) & _M16
    f3 = (r2 ^ r6) & _M16
    f4 = (r3 ^ r7) & _M16
    return [f4, f3, f2, f1]


def useful_function(uid: bytes, x: int, y: int) -> bytes:
    block_key = process_crypto(prepare_variables(uid, x, y))
    r1 = block_key[0] ^ 0x4163
    r2 = block_key[1] ^ 0x4344
    return bytes([r1 & 0xFF, (r1 >> 8) & 0xFF, r2 & 0xFF, (r2 >> 8) & 0xFF])


def crc16(data: bytes) -> int:
    """Libre CRC-16 over exactly ``data`` (table-driven, with final bit reversal).

    Identical algorithm in DiaBLE ``crc16`` and xDrip ``LibreUtils.computeCRC16``
    (which additionally skips the leading 2 CRC bytes of its input range).
    """
    crc = 0xFFFF
    for b in data:
        crc = ((crc >> 8) ^ CRC16_TABLE[(crc ^ b) & 0xFF]) & 0xFFFF
    reverse = 0
    for _ in range(16):
        reverse = ((reverse << 1) | (crc & 1)) & 0xFFFF
        crc >>= 1
    return reverse
