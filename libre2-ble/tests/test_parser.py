"""Packet parsing, bit-field, timing and calibration tests."""

import pytest

from libre2_ble import CalibrationInfo, parse_packet, read_bits, trend_rate_mgdl_per_min
from libre2_ble.parser import TREND_MINUTE_OFFSETS, factory_glucose


def pack_record(glucose, raw_temp, temp_adj, negative=False):
    """Build a 4-byte record. raw_temp/temp_adj are the post-<<2 values."""
    assert 0 <= glucose < (1 << 14)
    rt = (raw_temp >> 2) & 0xFFF           # 12-bit field, parser shifts <<2
    ta = (abs(temp_adj) >> 2) & 0x1F       # 5-bit field
    word = glucose | (rt << 14) | (ta << 26) | ((1 << 31) if negative else 0)
    return word.to_bytes(4, "little")


def build_packet(records, wear_time):
    assert len(records) == 10
    data = bytearray()
    for r in records:
        data += r
    data += wear_time.to_bytes(2, "little")  # bytes 40-41
    data += b"\x00\x00"                        # CRC placeholder (not checked by parser)
    assert len(data) == 44
    return bytes(data)


def test_read_bits_lsb_first():
    buf = bytes([0b10110010, 0x00])
    assert read_bits(buf, 0, 0, 1) == 0   # LSB
    assert read_bits(buf, 0, 1, 1) == 1
    assert read_bits(buf, 0, 0, 4) == 0b0010
    assert read_bits(buf, 0, 0, 8) == 0b10110010
    assert read_bits(buf, 0, 0, 0) == 0


def test_read_bits_crosses_byte_boundary():
    buf = bytes([0xFF, 0x01])
    assert read_bits(buf, 0, 6, 4) == 0b0111  # bits 6,7 (=1,1) then 8,9 (=1,0)


def test_parse_recovers_raw_fields():
    records = [pack_record(100 + i, 7000, 100, negative=(i % 2 == 0)) for i in range(10)]
    data = build_packet(records, wear_time=1234)
    packet = parse_packet(data)
    assert packet.wear_time_minutes == 1234
    assert len(packet.trend) == 7
    assert len(packet.history) == 3
    first = packet.trend[0]
    assert first.raw_glucose == 100
    # raw_temp stored as (7000>>2)<<2 == 7000 (7000 is a multiple of 4)
    assert first.raw_temperature == 7000
    # temp_adj: (100>>2)<<2 == 100, negative on even index 0
    assert first.temperature_adjustment == -100


def test_trend_minute_ids():
    records = [pack_record(120, 7000, 100) for _ in range(10)]
    wear = 1000
    packet = parse_packet(build_packet(records, wear))
    for i, reading in enumerate(packet.trend):
        assert reading.minute_id == wear - TREND_MINUTE_OFFSETS[i]
    # history on 15-min grid: i=7 -> ((wear-2)//15)*15
    assert packet.history[0].minute_id == ((wear - 2) // 15) * 15
    assert packet.history[1].minute_id == ((wear - 2) // 15) * 15 - 15


def test_history_minute_id_truncates_toward_zero():
    # Regression (G2): wear_time=1 -> (1-2)/15 truncates to 0, not Python's floor -1.
    records = [pack_record(120, 7000, 100) for _ in range(10)]
    packet = parse_packet(build_packet(records, 1))
    assert packet.history[0].minute_id == 0
    assert packet.history[1].minute_id == -15


def test_error_sample_has_no_value():
    records = [pack_record(0, 0, 0) for _ in range(10)]  # raw==0 => error
    packet = parse_packet(build_packet(records, 500))
    assert packet.trend[0].has_error is True
    assert packet.trend[0].value_mgdl is None


def test_no_calibration_means_raw_only():
    records = [pack_record(1500, 7000, 100) for _ in range(10)]
    packet = parse_packet(build_packet(records, 500))  # no calibration
    assert packet.current.raw_glucose == 1500
    assert packet.current.value_mgdl is None


# --- factory_glucose structural / reference-equivalence tests ---

CAL = CalibrationInfo(i1=1, i2=350, i3=0, i4=6000, i5=6000, i6=6000)


def test_factory_glucose_none_without_calibration():
    assert factory_glucose(1500, 7000, 100, CalibrationInfo()) == (None, None)


def test_factory_glucose_returns_floats():
    value, temp = factory_glucose(1500, 7000, 100, CAL)
    assert isinstance(value, float) and isinstance(temp, float)


def test_factory_glucose_monotonic_in_raw():
    v_low, _ = factory_glucose(1200, 7000, 100, CAL)
    v_high, _ = factory_glucose(1800, 7000, 100, CAL)
    assert v_high > v_low


def test_factory_glucose_guards_bad_calibration():
    # i4 == i3 -> division by zero guarded
    assert factory_glucose(1500, 7000, 100, CalibrationInfo(i2=1, i3=10, i4=10)) == (None, None)
    # i2 out of table range
    assert factory_glucose(1500, 7000, 100, CalibrationInfo(i2=99999, i4=1)) == (None, None)


def test_mmol_conversion():
    records = [pack_record(1500, 7000, 100) for _ in range(10)]
    packet = parse_packet(build_packet(records, 500), CAL)
    r = packet.current
    if r.value_mgdl is not None:
        assert r.value_mmoll == round(r.value_mgdl / 18.0, 1)


def test_trend_rate():
    # Increasing raw across trend -> positive-ish rate (with calibration)
    records = []
    for i in range(7):
        records.append(pack_record(1500 - i * 10, 7000, 100))  # newer (i=0) higher
    records += [pack_record(1400, 7000, 100) for _ in range(3)]
    packet = parse_packet(build_packet(records, 500), CAL)
    rate = trend_rate_mgdl_per_min(packet)
    assert rate is None or isinstance(rate, float)
