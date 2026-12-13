"""Parse a decrypted 44-byte BLE packet into glucose readings.

Bit layout and timing ported from DiaBLE ``Sensor.parseBLEData`` and
``readBits``; raw→mg/dL conversion from DiaBLE ``factoryGlucose`` (GPLv3).
"""

from __future__ import annotations

import math

from ._tables import T1, T2
from .crypto import u16le
from .models import CalibrationInfo, GlucoseReading, Libre2Packet

# Minute offsets (before wear time) of the 7 sparse trend points.
TREND_MINUTE_OFFSETS = [0, 2, 4, 6, 7, 12, 15]
_HISTORY_DELAY = 2


def _trunc_div(a: int, b: int) -> int:
    """Integer division truncating toward zero (matches Swift ``Int`` division).

    Python's ``//`` floors toward negative infinity; the DiaBLE reference
    truncates toward zero, which differs for a negative dividend (e.g.
    ``wear_time`` 0 or 1 just after a session starts).
    """
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b >= 0) else -q


def _round_half_away(x: float) -> int:
    """Round half away from zero (matches Swift ``round``).

    Python's built-in ``round`` is half-to-even; the reference rounds halves
    away from zero, which differs only on exact ``.5`` boundaries.
    """
    return math.floor(x + 0.5) if x >= 0 else math.ceil(x - 0.5)


def read_bits(buffer: bytes, byte_offset: int, bit_offset: int, bit_count: int) -> int:
    """LSB-first bit extraction (DiaBLE ``readBits``)."""
    if bit_count == 0:
        return 0
    res = 0
    for i in range(bit_count):
        total = byte_offset * 8 + bit_offset + i
        byte_index = total // 8
        bit = total % 8
        if total >= 0 and ((buffer[byte_index] >> bit) & 0x1) == 1:
            res |= 1 << i
    return res


def factory_glucose(
    raw_glucose: int,
    raw_temperature: int,
    temperature_adjustment: int,
    cal: CalibrationInfo,
) -> tuple[float | None, float | None]:
    """Convert a raw BLE value to (mg/dL, temperature °C) using FRAM calibration.

    Returns ``(None, None)`` when conversion is not possible (no calibration,
    error sample, or an out-of-domain intermediate). Mirrors DiaBLE
    ``factoryGlucose`` exactly.
    """
    if raw_glucose <= 0 or cal.is_empty or cal.i2 == 0:
        return None, None
    if not (1 <= cal.i2 <= len(T1)):
        return None, None
    if cal.i4 == cal.i3:
        return None, None

    x = 1000.0 + 71500.0
    y = 1000.0
    ca = 0.0009180023
    cb = 0.0001964561
    cc = 0.0000007061775
    cd = 0.00000005283566

    denom = temperature_adjustment + cal.i6
    if denom == 0:
        return None, None
    r = (raw_temperature * x) / denom - y
    if r <= 0:
        return None, None
    log_r = math.log(r)
    d = log_r**3 * cd + log_r**2 * cc + log_r * cb + ca
    if d == 0:
        return None, None
    temperature = 1.0 / d - 273.15

    g1 = 65.0 * (raw_glucose - cal.i3) / (cal.i4 - cal.i3)
    g2 = pow(1.045, 32.5 - temperature)
    g3 = g1 * g2

    v1 = T1[cal.i2 - 1]
    v2 = T2[cal.i2 - 1]
    if v2 == 0:
        return None, None
    value = _round_half_away((g3 - v1) / v2)
    return float(value), temperature


def parse_packet(
    data: bytes, calibration: CalibrationInfo | None = None
) -> Libre2Packet:
    """Decode a 44-byte decrypted packet into a :class:`Libre2Packet`.

    If ``calibration`` is provided, ``value_mgdl`` is filled in; otherwise only
    raw values are populated.
    """
    if len(data) < 44:
        raise ValueError(f"decrypted packet must be >= 44 bytes, got {len(data)}")

    cal = calibration or CalibrationInfo()
    wear_time = u16le(data[40], data[41])

    trend: list[GlucoseReading] = []
    history: list[GlucoseReading] = []

    for i in range(10):
        off = i * 4
        raw_glucose = read_bits(data, off, 0, 0xE)
        raw_temperature = read_bits(data, off, 0xE, 0xC) << 2
        temp_adj = read_bits(data, off, 0x1A, 0x5) << 2
        if read_bits(data, off, 0x1F, 0x1) != 0:
            temp_adj = -temp_adj

        if i < 7:
            minute_id = wear_time - TREND_MINUTE_OFFSETS[i]
            is_trend = True
        else:
            minute_id = _trunc_div(wear_time - _HISTORY_DELAY, 15) * 15 - 15 * (i - 7)
            is_trend = False

        has_error = raw_glucose == 0
        value_mgdl = None
        temperature_c = None
        if not has_error:
            value_mgdl, temperature_c = factory_glucose(
                raw_glucose, raw_temperature, temp_adj, cal
            )

        reading = GlucoseReading(
            raw_glucose=raw_glucose,
            raw_temperature=raw_temperature if not has_error else 0,
            temperature_adjustment=temp_adj,
            minute_id=minute_id,
            is_trend=is_trend,
            has_error=has_error,
            value_mgdl=value_mgdl,
            temperature_c=temperature_c,
        )
        (trend if is_trend else history).append(reading)

    return Libre2Packet(wear_time_minutes=wear_time, trend=trend, history=history)


def trend_rate_mgdl_per_min(packet: Libre2Packet) -> float | None:
    """Rough rate of change from the trend points (mg/dL per minute).

    Uses the most recent valid trend reading and the oldest valid one in the
    packet. Returns ``None`` if fewer than two calibrated readings are present.
    """
    pts = [
        r
        for r in packet.trend
        if r.value_mgdl is not None and not r.has_error
    ]
    if len(pts) < 2:
        return None
    newest, oldest = pts[0], pts[-1]
    dt = newest.minute_id - oldest.minute_id
    if dt == 0:
        return None
    return (newest.value_mgdl - oldest.value_mgdl) / dt
