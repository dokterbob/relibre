# Review gate log

Record of the four review gates. The orchestrator did the implementation
directly (to avoid handoff loss on tightly-coupled protocol+integration code) and
used fresh-eyes `/code-review` subagents at elevated effort for the two critical
correctness gates (G2, G3), per the plan.

## G1 — Protocol confirmation (post-P0)

- **Method:** static APK inspection via REA + shell (`strings`/byte scans), then
  verification of every value against the GPLv3 reference source.
- **Finding:** the Libre 2 UUIDs, subcommand values and crypto constants are NOT
  in cleartext in the APK — they live in PairIP-packed native code. JADX would not
  recover them (it decompiles DEX, not packed native), so escalation was correctly
  skipped. The APK does confirm the `com.adc.sensorComm` class architecture and
  notification use (CCCD `00002902`).
- **Resolution:** authoritative values taken from DiaBLE. At this gate only the CRC
  was checked against a second source (xDrip+); the Juggluco comparison came later. See
  [`P0-confirmed-facts.md`](./P0-confirmed-facts.md).
- **Verdict: PASS** — all values reconciled with Appendix A; byte-order resolved
  (`UInt16(high,low) = (high<<8)|low`).

## G2 — Protocol library correctness (post-P1, critical)

- **Method:** `/code-review` at high effort over `libre2-ble/libre2_ble`,
  compared with the DiaBLE source; 42 unit tests (CRC16
  known-answer vector = 19459, encrypt/decrypt + FRAM round-trips, bit-field and
  timing structural tests).
- **Findings (all addressed):**
  1. *(important)* History timestamp off-by-15 min for `wear_time` 0–1: Python `//`
     floors where Swift truncates toward zero. **Fixed** with `_trunc_div`
     (truncate toward zero); regression test added.
  2. *(nit)* `decrypt_ble` accepted 47–66 byte buffers silently. **Fixed** —
     requires exactly 46 bytes.
  3. *(nit)* `factory_glucose` used banker's rounding vs the reference's
     round-half-away. **Fixed** with `_round_half_away`.
  4. *(nit)* `decode_serial` raised `FramError` for a shape error while
     `Libre2Sensor` raised `ValueError`. **Fixed** — both raise `ValueError`.
- **Verdict: PASS** — findings fixed, 42 tests green.
- **Missed at this gate, found later and fixed:** FRAM checksums were not verified, so a wrong
  UID could yield a bogus calibration; generation 2 sensors were not rejected; the serial
  number had the wrong first character; the docs told callers to increment the unlock count
  after the login instead of before.

## G3 — BLE lifecycle + secret handling (post-P2, critical)

- **The initial self-audit passed this code, and was wrong.** `/code-review` then found:
  1. *(important)* Persisting the unlock count reloaded the entry, so it reconnected forever.
     **Fixed:** no update listener; the options and reconfigure flows reload explicitly.
  2. *(important)* The stale-data timeout was defined but unused, so an old glucose value could
     stay on display. **Fixed** with a watchdog.
  3. *(important)* A client that failed after connecting was never released. **Fixed.**
  4. *(nits)* Validation mismatch for the US option (option removed: that sensor has no BLE
     stream); low/high thresholds could be reversed (now rejected).
- **Also found while fixing:** the first login used count 0 and a write without response, where
  DiaBLE uses 1 and a write with response. Backoff reset on every connect, so a rejected login
  would have retried quickly and used up counts. There was no way to edit values after setup.
- **Tests:** 26. Reintroducing bug 1 makes its regression test fail.
- **Verdict:** findings fixed. The rewritten connection code has **not** had a second
  independent review.

## G4 — Release readiness (post-P3)

**NOT PASSED.** See the open items in the [README](../README.md#status).
