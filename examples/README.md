# Example: glucose alerts for a pet

Not a medical device, and never your only low-glucose alarm. These alerts depend on the
sensor, the Bluetooth link, Home Assistant, your network and your phone. If Home Assistant
itself stops, nothing here can tell you.

**Every number is a starting point to agree with your vet, not a medical recommendation.**
mg/dL values need a calibration, and the formula behind them is approximate.

Tested only with made-up glucose curves in simulated time, never with a real sensor or a real
phone.

## What you get

| Alert | Goes off when |
| --- | --- |
| Low | glucose is at or below your low level |
| Heading low | glucose will be at your low level within 45 minutes if the trend of the past hour continues |
| Not recovering | food was logged for a low and, 15 minutes later, no clear rise was seen. No readings also count as "no rise seen" |
| Dropping again | within 8 hours after a low, glucose fell 25 mg/dL from its highest point since, is still falling, and insulin may still be active |
| No data | no reading for 15 minutes, for any reason, or the settings make no sense |

Alerts repeat until you acknowledge them, on the phone or on a dashboard. An acknowledgement
covers one alert, so acknowledging "heading low" does not silence "low". It also runs out: if the
problem is still there after the quiet period (15 minutes for "low"), the alert returns. There is
no "all clear" message.

`sensor.pet_glucose_status` shows one word or phrase. Only `ok` means that there are recent
readings, enough history for a projection, and no alert.

## Install

1. Copy `blueprints/automation/libre2/` to `blueprints/automation/libre2/` in your Home
   Assistant configuration folder, and `packages/pet_glucose.yaml` to `packages/`.
2. Add this to `configuration.yaml`, unless you already use packages:

   ```yaml
   homeassistant:
     packages: !include_dir_named packages
   ```

3. In `pet_glucose.yaml`, go through the block marked `SETTINGS` with your vet. For mmol/L, set
   `unit: mmol/L` and divide the glucose values by 18.
4. In the script `pet_notify`, fill in your phone. Until you do, alerts only show inside Home
   Assistant, without a sound.
5. Restart Home Assistant. Set **Pet glucose source entity** to your glucose entity. The entity
   ID contains the serial number: `sensor.<serial number>_glucose`, or
   `sensor.<serial number>_glucose_mmol_l`. Either works.
6. Run **Test pet alert**, with your phone muted and locked. Then unplug the Bluetooth proxy and
   check that "No data" arrives.

Put these on a dashboard: the status sensor, the scripts **Log pet food** and **Log pet
insulin**, and the five **Acknowledge** buttons. If you logged something late, correct the time
in **Pet last food** or **Pet last insulin**.

**With every new sensor, change the source entity.** The entity IDs change with the serial
number. If you forget, you get the "No data" alert.

For a second pet, copy the package and replace `pet_` and `PET_` everywhere.

## Good to know

- **A projection is a straight line.** It cannot see food or insulin coming, so expect some
  false alarms, and lows that come faster than it predicts.
- **The projection needs 45 minutes of readings** after a new sensor or a long gap. The status is
  `trend not ready` until then; a reading at or below the low level still alerts.
- **During an outage, alerts keep their last answer for an hour.** They do not go off because
  readings stopped.
- **Insulin counts as "may be active" unless your log rules it out.** With no entry in the past
  24 hours, the alert assumes you did not keep the log.
- **An alert can be up to 5 minutes late** (10 for dropping again, 15 for no data) if it starts
  right after the previous one ended.
- **The status sensor stores an hour of readings in its attributes**, so a restart does not lose
  them. To keep them out of your database, exclude `sensor.pet_glucose_status` from the recorder.

## Why it is built this way

- **Not the integration's trend rate:** it covers 15 minutes, so a slow fall with a flat stretch
  looks harmless, and noise looks like a trend.
- **Not the `trend`, `derivative` or `statistics` integrations:** `trend` and `derivative` lose
  their samples on a restart; `trend` then shows its old answer until it has new ones.
  `statistics` reloads its samples, but only compares the first and the last, so one noisy
  reading shifts the result.
- **No `for:` and no waiting.** Everything is worked out again every minute from stored
  timestamps. A restart or a missed state change cannot cancel an alert.
- **Not the `alert` integration:** it treats `unavailable` as solved.
- **Package and blueprint:** the package holds what belongs together (helpers, calculation,
  settings). The repeating alert is a blueprint, which you can use for other problem sensors too.
