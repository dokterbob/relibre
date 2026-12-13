"""Data models for the Libre 2 BLE protocol library."""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum


class SensorState(IntEnum):
    """Libre sensor lifecycle state (xDrip ``LibreUtils.isSensorReady`` mapping)."""

    NOT_ACTIVATED = 0x01
    WARMING_UP = 0x02  # "starting" — usable but still in the ~1 h warm-up
    ACTIVE = 0x03      # "ready" — normal operation
    EXPIRED = 0x04
    SHUTDOWN = 0x05
    FAILURE = 0x06
    UNKNOWN = 0xFF

    @classmethod
    def from_byte(cls, value: int) -> "SensorState":
        try:
            return cls(value)
        except ValueError:
            return cls.UNKNOWN

    @property
    def is_usable(self) -> bool:
        """True while the sensor delivers live glucose (warm-up or active)."""
        return self in (SensorState.WARMING_UP, SensorState.ACTIVE)


@dataclass(frozen=True)
class CalibrationInfo:
    """Per-sensor factory calibration extracted from decrypted FRAM.

    These values (``i1``..``i6``) are required to convert raw BLE glucose
    values to mg/dL. They are captured once over NFC when streaming is enabled
    (e.g. by Juggluco) and must be supplied to the parser.
    """

    i1: int = 0
    i2: int = 0
    i3: int = 0
    i4: int = 0
    i5: int = 0
    i6: int = 0

    @property
    def is_empty(self) -> bool:
        return self == CalibrationInfo()


@dataclass
class GlucoseReading:
    """One glucose sample decoded from a BLE packet.

    ``value_mgdl`` is ``None`` when no :class:`CalibrationInfo` was supplied
    (the raw value is still available and self-consistent).
    """

    raw_glucose: int
    raw_temperature: int
    temperature_adjustment: int
    minute_id: int           # sensor-relative minute index of this sample
    is_trend: bool           # True = 1-min trend point, False = 15-min history point
    has_error: bool          # raw_glucose == 0
    value_mgdl: float | None = None
    temperature_c: float | None = None

    @property
    def value_mmoll(self) -> float | None:
        if self.value_mgdl is None:
            return None
        return round(self.value_mgdl / 18.0, 1)


@dataclass
class Libre2Packet:
    """A fully parsed 44-byte decrypted BLE packet."""

    wear_time_minutes: int
    trend: list[GlucoseReading]    # 7 points, most recent first (minute offsets 0,2,4,6,7,12,15)
    history: list[GlucoseReading]  # 3 points on the 15-minute grid

    @property
    def current(self) -> GlucoseReading | None:
        """Most recent trend reading (the 'now' value), or None if unavailable."""
        return self.trend[0] if self.trend else None
