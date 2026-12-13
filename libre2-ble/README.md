# libre2-ble

Pure-Python library for the **FreeStyle Libre 2** BLE/NFC protocol: decrypt the
1-per-minute BLE streaming packets and the NFC FRAM image, and parse glucose +
trend. No Home Assistant (or any other framework) dependency — just the protocol.

It is a port of DiaBLE's implementation (GPLv3), checked against Juggluco's. Decryption is
a pure function of the sensor UID plus public constants; no Abbott server is involved.

Only **security generation 1** sensors are supported (most European Libre 2 and 2+).
`security_generation(patch_info)` tells you which one you have.

## Install

Not published on PyPI yet. From a checkout, with [uv](https://docs.astral.sh/uv/):

```bash
uv sync
uv run pytest
```

Python ≥ 3.10, zero runtime dependencies.

## Quick start

```python
from libre2_ble import Libre2Sensor, CalibrationInfo

sensor = Libre2Sensor(
    uid=bytes.fromhex("2ea6110000a407e0"),   # 8-byte sensor UID
    patch_info=bytes.fromhex("9d083001 5f00".replace(" ", "")),
    unlock_code=42,        # the streaming unlock code chosen when enabling
    unlock_count=0,        # last used count; 0 if streaming was just enabled
    calibration=CalibrationInfo(i1=..., i2=..., i3=..., i4=..., i5=..., i6=...),
)

# 1. Increment and persist the count, then write to F001 *with response*:
sensor.unlock_count += 1
payload = sensor.unlock_payload()

# 2. Subscribe to notifications on F002 and feed each assembled 46-byte packet:
packet = sensor.decrypt_packet(notification_bytes)
reading = packet.current            # GlucoseReading
print(reading.value_mgdl, reading.value_mmoll, reading.raw_glucose)
```

GATT UUIDs are exported as `SERVICE_UUID` (`FDE3`), `WRITE_CHAR_UUID` (`F001`),
`NOTIFY_CHAR_UUID` (`F002`).

## Getting the per-sensor values

You need the UID, the patchInfo read when streaming was enabled, the unlock code and the BLE
MAC. See the [integration README](../ha-libre2/README.md) for what is known about obtaining
them.

## mg/dL calibration needs FRAM

The BLE packet carries **raw** values. Converting to mg/dL uses a per-sensor
factory calibration (`i1`..`i6`) that lives in the sensor's **FRAM**. Capture the
FRAM once over NFC during the enable step and pass a `CalibrationInfo` (or call
`sensor.load_calibration_from_fram(encrypted_fram)`). Without it, the library
still returns self-consistent **raw** values but `value_mgdl` is `None`.

## Validation status (read this)

- **Cipher:** matches Juggluco's separately written C++ code on 2,000 random inputs (BLE
  decryption, login payload, FRAM). Eight of those cases run in the test suite.
- **CRC-16:** matches a known answer from xDrip+.
- **mg/dL formula:** ported from DiaBLE only, with no known-answer test. Juggluco uses a
  different, more elaborate algorithm.
- **Live sensor:** never tested.

**Do not rely on the mg/dL output until you have compared it with another reader.** This is
a DIY tool, not a medical device.

## License

GPL-3.0-or-later. Derived from DiaBLE and xDrip+, with test vectors from Juggluco (all GPLv3). It uses
only constants and algorithms already published by those projects; it does not
contain or redistribute any Abbott key, certificate or application code.
