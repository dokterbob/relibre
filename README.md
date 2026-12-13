# FreeStyle Libre 2 for Home Assistant (BLE)

Read a **FreeStyle Libre 2** continuous glucose sensor directly in Home
Assistant over Bluetooth — **no phone kept on standby**. Glucose, trend and
alarms become native HA entities. Built for monitoring a diabetic pet (a cat) but
works for any Libre 2 you own.

It reads the sensor's 1-per-minute encrypted BLE stream through Home Assistant's
Bluetooth stack — typically via an **ESPHome Bluetooth Proxy** near the animal —
and decrypts it locally with the [`libre2-ble`](./libre2-ble) library. Nothing
leaves your network; there is no Abbott account and no cloud.

> ⚠️ **Not a medical device.** This is a DIY tool built on community-reverse-
> engineered protocols. Do not use it for dosing decisions. See *Limitations*.

## What you need

1. A **first-generation FreeStyle Libre 2** (most European ones; patchInfo byte 2 is
   `30`-`38`). US and other second-generation sensors are rejected during setup.
2. An **active-capable** Bluetooth path within ~5–10 m of the sensor:
   - an **ESP32** (or RP2040/RP2350) running the stock
     [ESPHome Bluetooth Proxy](./docs/esphome-bluetooth-proxy.yaml), **or**
   - the Home Assistant host's own Bluetooth adapter, if it is in range.
   Advertisement-only proxies (BK72xx/LN882x) do **not** work.
3. A way to enable streaming over NFC and read out the sensor values. **This is the
   unsolved part**; see Step 1.

<!-- ha-marketplace:exclude-start -->
## Install

**Never tested on a real sensor**, so expect to debug. You need Home Assistant 2026.10 or newer.

[![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=dokterbob&repository=relibre&category=integration)

Or add `dokterbob/relibre` by hand in the Marketplace (HACS before 2026.11), type *Integration*.

`libre2-ble` is not on PyPI yet, so Home Assistant fetches it from GitHub **every time it
starts**. Without internet at that moment the integration does not load, and neither do its
alarms.

The tests run on Home Assistant 2026.10.4. They also passed once on 2026.12.2.
<!-- ha-marketplace:exclude-end -->

## Step 1: Enable streaming and collect the sensor values

> **Enabling streaming here takes Bluetooth away from the phone app for this sensor**,
> including its low-glucose alarms. Practise on a spare or nearly expired sensor, not the one
> your cat relies on.

| Value | Notes |
| --- | --- |
| Sensor UID | 8 bytes, ending in `E0` |
| patchInfo | 6 bytes, **as read when streaming was enabled** |
| Unlock code | the number used when enabling (DiaBLE's default is 42) |
| Unlock count | the last one used; 0 if streaming was just enabled |
| BLE MAC | returned by the enable command |
| FRAM dump | 344 bytes, encrypted; needed for mg/dL, plus the patchInfo read with it |

How to get them, none of it tried on a real sensor:

- **DiaBLE (iPhone):** its source logs the UID, patchInfo, unlock code, unlock count and MAC.
  This is the best-supported option.
- **Juggluco (Android):** it can enable streaming, but a search of its Java source found no
  screen or export showing the UID, patchInfo or unlock code. Do not count on it.
- **Flipper Zero (`flipncgm`):** not investigated.

## Step 2 — Add the integration in Home Assistant

- If the sensor is discovered over Bluetooth you'll get a notification; otherwise
  go to **Settings → Devices & services → Add integration → FreeStyle Libre 2**.
- Enter the values from Step 1. Use *Reconfigure* later to correct them, raise the unlock
  count or add a FRAM dump.

### Entities

| Entity | Notes |
| --- | --- |
| `sensor` Glucose (mg/dL) | current value; `None` until calibration is provided |
| `sensor` Glucose (mmol/L) | derived from mg/dL |
| `sensor` Glucose (raw) | disabled by default; always available |
| `sensor` Trend rate (mg/dL/min) | from the in-packet trend points |
| `sensor` Sensor age (min) | disabled by default |
| `binary_sensor` Glucose low / high | compared to your thresholds |

Set the **low/high thresholds** in the integration's *Configure* (options) dialog,
then build automations/alarms off the binary sensors.

The entity IDs start with the serial number of the sensor, so a new sensor gets new ones.

[`examples/`](./examples) has ready-made alerts (heading low, not recovering after food,
dropping again, no data) that repeat until acknowledged and only need one change per sensor.

## Removing it

Delete the sensor under **Settings → Devices & services → FreeStyle Libre 2**. This also deletes
the stored sensor values. Keep a copy if you want to add the same sensor again: the unlock count
must stay above the last one used. If you installed the examples, remove those files too.

## How it works

```
Libre 2 ──BLE 1/min encrypted──▶ ESP32 (stock ESPHome Bluetooth Proxy, active)
                                   │ HA Bluetooth hands over a connectable device
                                   ▼
        custom_components/libre2 ── establish_connection (fresh client, ≥10 s)
                                   ├─ count += 1, write login (with response) → F001
                                   ├─ subscribe notifications      → F002
                                   ├─ assemble 20+18+8 → 46 bytes, decrypt (libre2-ble)
                                   └─ push glucose/trend to entities; reconnect w/ backoff
```

The connection is kept **open** (active), like the `yalexs_ble`/`switchbot`
integrations — not an advertisement-poll pattern. Each open connection uses one
of the proxy's connection slots (ESP32 default: 3).

## Limitations & honesty

- **Never tested on a real sensor.** See the [runbook](./docs/hardware-runbook.md).
- **mg/dL is approximate.** The formula comes from DiaBLE and will not exactly match Abbott's
  app or Juggluco.
- **Do not make this your only low-glucose alarm.** If the link goes silent the entities
  become *unavailable* after 2.5 minutes and the low/high sensors stop reporting. Add an
  automation that alerts on *unavailable* too, like the one in [`examples/`](./examples).
- **Single consumer.** Streaming to HA disables the phone app's BLE for that
  sensor. NFC scans still work.
- **Calibration needs FRAM.** No FRAM → raw values only.
- **Range & slots.** The proxy/adapter must be in BLE range; each sensor holds one
  connection slot.

## Project status

Code and tests are done; nothing has been tried on a real sensor. Still open:

1. A confirmed way to get the sensor's UID, patchInfo and unlock code (Step 1).
2. mg/dL accuracy. The formula comes from a single source.
3. `libre2-ble` on PyPI, and a first release.

| Path | What it is |
| --- | --- |
| [`custom_components/libre2/`](./custom_components/libre2) | The integration |
| [`libre2-ble/`](./libre2-ble) | Protocol library in pure Python, without Home Assistant |
| [`examples/`](./examples) | Ready-made alerts |
| [`docs/`](./docs) | [Protocol facts](./docs/P0-confirmed-facts.md), [hardware runbook](./docs/hardware-runbook.md), [proxy config](./docs/esphome-bluetooth-proxy.yaml), [review log](./docs/gate-log.md) |

## Development

Dependencies are managed with [uv](https://docs.astral.sh/uv/). Run `uv run pytest` at the top level
for the integration, and in `libre2-ble/` for the library.

To release:

1. Set up a trusted publisher for `libre2-ble` on PyPI (workflow `publish.yml`, environment
   `pypi`), then push the tag `libre2-ble-v0.1.0`. Do not make a GitHub release for it: the
   Marketplace would take that for a version of the integration.
2. Change the requirement in `manifest.json` to `libre2-ble==0.1.0`.
3. Give the repository a description and topics. Once CI passes, publish a GitHub release with
   the version from `manifest.json` as its tag.

Being listed for everyone then takes a pull request to
[hacs/default](https://contributors.home-assistant.io/marketplace/guides/catalog/).

## Privacy & license

All decryption is local. The per-sensor secrets live only in the config entry and
are never logged (logs reference the sensor serial, not the UID or MAC). Downloaded
diagnostics leave out the secrets, the serial number and all glucose readings. Licensed
**GPL-3.0-or-later**; built on the GPLv3 projects DiaBLE and xDrip+. No
Abbott keys, certificates or app code are included.

An independent project, not made, endorsed or supported by Abbott. FreeStyle and Libre are
trademarks of Abbott, used here only to say which sensor this reads.
