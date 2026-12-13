# P4 — Hardware bring-up runbook (live sensor)

This is the step the sandbox could not execute: validating the integration
against a **real Libre 2 sensor** through a **real Bluetooth proxy**. Follow it
with a spare/expiring sensor before relying on it for the cat. Each step has an
explicit **PASS/FAIL** check.

Everything before this (protocol library, HA integration) is validated offline;
this runbook closes the one remaining gap — that decrypted glucose matches the
phone app on real hardware.

## 0. Prerequisites

- [ ] A FreeStyle Libre 2 sensor you can afford to dedicate to HA (streaming is
      single-consumer for the sensor's life).
- [ ] An ESP32 flashed with [`esphome-bluetooth-proxy.yaml`](./esphome-bluetooth-proxy.yaml),
      adopted in HA, placed within ~5 m of the sensor. (Or a HA-host adapter in range.)
- [ ] A way to collect the sensor values (integration README, Step 1). Resolve this first.
- [ ] HA with `custom_components/libre2` copied in and `libre2-ble` installed in its Python
      environment (neither is published yet).
- [ ] Another glucose reader for comparison: NFC scans or a blood meter.

## 1. Enable streaming and collect the values

Follow Step 1 of the [integration README](../ha-libre2/README.md). Then disconnect or
uninstall the app you used, so it does not hold the connection or use up unlock counts.

- **PASS:** you have all the values, and patchInfo byte 2 is `30`-`38`.
- **FAIL:** a value is missing. Stop here; the integration cannot work without it.

## 2. Confirm the BLE identifiers (optional but recommended)

Capture a short **Bluetooth HCI snoop log** to corroborate the P0 facts on real
hardware:

1. Android *Developer options → Enable Bluetooth HCI snoop log*; reproduce a
   connection; pull `btsnoop_hci.log`; open in Wireshark.
2. Confirm: service **`FDE3`**, a write to **`F001`** (12-byte unlock payload),
   notifications on **`F002`** arriving ~once per minute in 20+18+8 byte chunks.

- **PASS:** UUIDs and cadence match [`P0-confirmed-facts.md`](./P0-confirmed-facts.md).
- **FAIL:** Different UUIDs → the sensor is not a Libre 2 (check patchInfo), or a
  firmware variant; capture details and open an issue before proceeding.

## 3. Configure the integration

1. HA → *Add integration → FreeStyle Libre 2* (or accept the discovery).
2. Enter the Step-1 values; paste FRAM hex if you have it.

- **PASS:** The config flow creates a device with a glucose sensor entity.
- **FAIL — "invalid_fram":** the FRAM hex, UID or patchInfo don't agree; re-capture.
- **FAIL — immediately unavailable:** proceed to Step 4.

## 4. First live connection

Watch *Settings → Devices & services → libre2 → device*, and HA logs
(set `logger: custom_components.libre2: debug`).

- **PASS:** Within a couple of minutes the glucose entity shows a value and
  updates roughly every minute; logs show `connected and subscribed`.
- **FAIL — never connects:**
  - Proxy not in range / not **active** → move it closer; confirm
    `bluetooth_proxy: active: true` and an ESP32/RP2 board.
  - All proxy connection slots in use → free a slot (ESP32 default 3).
  - Another consumer already owns the stream (the phone app) → ensure the phone
    isn't actively connected; the sensor streams to one consumer.
- **FAIL — connects then CRC errors every packet:** the UID is wrong → re-capture
  the UID (most common cause of decrypt failure).
- **FAIL — connects, drops, reconnects repeatedly:** the login is probably rejected. Check
  the unlock code and that patchInfo is the one read when streaming was enabled, then raise
  the unlock count with *Reconfigure*.

## 5. Accuracy check (the critical one)

Compare at least 20 readings with NFC scans or a blood meter, spread over a day and including
low and high values. Write down both numbers each time.

This formula is not the one Abbott's app uses, so exact agreement is not expected, and no
tolerance has been established. Agree with your vet what difference is acceptable.

- **FAIL — mg/dL is blank:** no calibration. Add a FRAM dump with *Reconfigure*.
- **FAIL — a consistent offset or large differences:** do not use the mg/dL values or alarms.

## 6. Unlock-count behaviour

The login count increments per connection and is persisted to the config entry.

- **PASS:** Reconnections (e.g. after moving out of range and back) keep working
  without re-entering anything.
- **FAIL — login rejected after a while:** the sensor expects a monotonic count.
  If HA and the sensor desync (e.g. after a failed write), raise the unlock
  count with *Reconfigure*.

## 7. Soak & alarms

- [ ] Leave it running for 24 h; confirm ~1 update/min and automatic reconnects.
- [ ] Set low/high thresholds in the integration options; confirm the
      `binary_sensor`s toggle and your automation/alarm fires.
- [ ] Unplug the proxy; confirm the entities go unavailable within 2.5 minutes and that you
      get an alert.

- **PASS / End state:** glucose + trend on an HA dashboard with working range
  alarms, phone-free.

## Troubleshooting quick reference

| Symptom | Likely cause | Action |
| --- | --- | --- |
| Never connects | proxy out of range / not active / slots full | move proxy, set `active: true`, free a slot |
| CRC error every packet | wrong UID | re-capture UID |
| mg/dL blank | no calibration | capture & enter FRAM |
| mg/dL off by factor/offset | bad calibration / wrong region | re-dump FRAM; see step 5 |
| Login rejected over time | unlock-count desync | raise it with *Reconfigure* |
| Phone app lost Bluetooth | expected — single consumer | use NFC on the phone, or a separate sensor |

Report results back into [`P0-confirmed-facts.md`](./P0-confirmed-facts.md) and
the integration README so the "validated on live hardware" caveat can be lifted.
