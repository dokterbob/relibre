# relibre — FreeStyle Libre 2 → Home Assistant (BLE)

Monitor a FreeStyle Libre 2 glucose sensor **natively in Home Assistant over
Bluetooth, phone-free** — built to watch a diabetic cat's CGM. The Libre 2
protocol for first-generation sensors is solved in open source (DiaBLE, Juggluco): BLE and FRAM
decryption are pure functions of the sensor UID + public constants, with no
Abbott server and no per-sensor activation secret. This project ports that public
protocol into a clean library and a HACS-style integration (not published yet).

## Repositories

| Path | What it is |
| --- | --- |
| [`libre2-ble/`](./libre2-ble) | Pure-Python protocol library: crypto, BLE stream decrypt, login unlock, 44-byte parser, raw→mg/dL calibration, FRAM decrypt. No HA dependency. 52 tests. |
| [`ha-libre2/`](./ha-libre2) | HACS Home Assistant integration wrapping the library: Bluetooth discovery + config flow, persistent active-connection coordinator, glucose/trend entities, low/high alarms. 26 tests (mocked Bluetooth). |

## Docs

- [`docs/P0-confirmed-facts.md`](./docs/P0-confirmed-facts.md) — the protocol facts
  (constants, UUIDs `FDE3`/`F001`/`F002`, subcommands, calibration), with evidence
  and the finding that the Abbott app's internals are PairIP-packed.
- [`docs/esphome-bluetooth-proxy.yaml`](./docs/esphome-bluetooth-proxy.yaml) — stock
  ESP32 proxy config.
- [`docs/hardware-runbook.md`](./docs/hardware-runbook.md) — the live-sensor bring-up
  (P4) with pass/fail checks and troubleshooting.
- [`docs/gate-log.md`](./docs/gate-log.md) — the review-gate record (G1–G4).

## Status

Code and tests are done; **nothing has been tried on a real sensor**. Still open:

1. A confirmed way to get the sensor's UID, patchInfo and unlock code (integration README,
   Step 1).
2. mg/dL accuracy. The formula comes from a single source.
3. Publishing: `libre2-ble` is not on PyPI, and the `dokterbob/ha-libre2` repository that
   `manifest.json` links to does not exist yet.

## Development

Dependencies are managed with [uv](https://docs.astral.sh/uv/). Run this in `libre2-ble/` or
`ha-libre2/`:

```bash
uv run pytest
```

## Architecture

```
Libre 2 ──BLE 1/min encrypted──▶ ESP32 (ESPHome Bluetooth Proxy, active)
                                   │  HA Bluetooth → connectable BLEDevice
                                   ▼
        custom_components/libre2 ── uses ──▶ libre2-ble
             login → subscribe → assemble → decrypt → parse → entities + alarms
```

## Safety & license

Not a medical device; do not use for dosing. Reading your own sensor (including a
pet's) is standard DIY CGM. **GPL-3.0-or-later**, derived from the GPLv3 projects
above; no Abbott keys, certificates or app code are redistributed.
