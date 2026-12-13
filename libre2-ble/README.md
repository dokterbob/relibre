# libre2-ble

Pure-Python library for the **FreeStyle Libre 2** BLE/NFC protocol: decrypt the
1-per-minute BLE streaming packets and the NFC FRAM image, and parse glucose +
trend. No Home Assistant (or any other framework) dependency — just the protocol.

It is a faithful port of the public, field-proven algorithms from the GPLv3
projects **DiaBLE**, **xDrip+** and **Juggluco**. The Libre 2's BLE per-packet
decryption and FRAM decryption are pure functions of the sensor UID plus
hardcoded constants — there is **no Abbott server and no per-sensor activation
secret** involved.

## Install

```bash
pip install libre2-ble            # once published
pip install -e .                  # from a checkout
```

Python ≥ 3.10, zero runtime dependencies.

## Quick start

```python
from libre2_ble import Libre2Sensor, CalibrationInfo

sensor = Libre2Sensor(
    uid=bytes.fromhex("2ea6110000a407e0"),   # 8-byte sensor UID
    patch_info=bytes.fromhex("9d083001 5f00".replace(" ", "")),
    unlock_code=42,        # the streaming unlock code chosen when enabling (e.g. Juggluco)
    unlock_count=0,        # increments by 1 on every BLE connection
    calibration=CalibrationInfo(i1=..., i2=..., i3=..., i4=..., i5=..., i6=...),
)

# 1. On connect, write this to the F001 (login) characteristic:
payload = sensor.unlock_payload()
sensor.unlock_count += 1            # persist the new count

# 2. Subscribe to notifications on F002 and feed each assembled 46-byte packet:
packet = sensor.decrypt_packet(notification_bytes)
reading = packet.current            # GlucoseReading
print(reading.value_mgdl, reading.value_mmoll, reading.raw_glucose)
```

GATT UUIDs are exported as `SERVICE_UUID` (`FDE3`), `WRITE_CHAR_UUID` (`F001`),
`NOTIFY_CHAR_UUID` (`F002`).

## Getting the per-sensor values

The four secrets — **UID, patchInfo, unlock code, BLE MAC** — cannot be read from
BLE advertisements and must be captured once over NFC when streaming is enabled.
The easiest route for non-experts is the free Android app **Juggluco** (scan the
fresh sensor once; read the values from its settings/export). See the integration
repo's README and hardware runbook for the exact steps.

A Libre 2 streams to a **single consumer** for the sensor's life: enabling
streaming to your reader takes the stream away from the phone app (NFC scans still
work). Test on a spare/expiring sensor first.

## mg/dL calibration needs FRAM

The BLE packet carries **raw** values. Converting to mg/dL uses a per-sensor
factory calibration (`i1`..`i6`) that lives in the sensor's **FRAM**. Capture the
FRAM once over NFC during the enable step and pass a `CalibrationInfo` (or call
`sensor.load_calibration_from_fram(encrypted_fram)`). Without it, the library
still returns self-consistent **raw** values but `value_mgdl` is `None`.

## Validation status (read this)

This library reproduces the reference algorithms step-for-step and its constants
are cross-checked across three independent implementations (see
`../docs/P0-confirmed-facts.md`). The test suite covers:

- a **CRC-16 known-answer vector** from xDrip's unit tests;
- **round-trip / property** tests (encrypt→decrypt and FRAM self-inverse) over
  many random UIDs;
- **structural** tests of bit-fields, timing and the calibration path.

It has **not** been validated end-to-end against a live sensor in this build (no
hardware was present). True glucose-accuracy confirmation — that a decrypted value
matches the phone app for the same minute — is a hardware bring-up step documented
in the integration repo's runbook. **Do not treat the mg/dL output as
clinically validated.** This is a DIY tool, not a medical device.

## License

GPL-3.0-or-later. Derived from GPLv3 projects (DiaBLE, xDrip+, Juggluco). It uses
only constants and algorithms already published by those projects; it does not
contain or redistribute any Abbott key, certificate or application code.
