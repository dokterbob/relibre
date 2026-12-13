# P0 — Protocol confirmation (Gate G1 artifact)

Status: **complete**. This note locks the protocol facts P1 ports, with evidence, and
reconciles them against Appendix A of the plan.

## Method & the decisive finding about the APK

The APK (`com.abbott.adc.freestyle.libre.nl.zip`) was extracted into an isolated dir and
inspected statically (no execution). Member hashes match Appendix B exactly:
`base.apk` = `168a7e31…`, `split_config.arm64_v8a.apk` = `b0e155c9…`.

**What the APK confirms:**
- The `com.adc.sensorComm` class tree matches Appendix B exactly — `ble.{BLEScanner,
  BleConnection, BleCharacteristic, BleManager, …}`, `ble.model.{EnableNotificationRequest,
  ReadCharacteristicRequest, …}`, `NfcMessageHandler`, `nfc.model.{SessionCommandRequest,
  SessionBeginRequest, …}`, `SensorCommLibrary`. This is a **generic BLE/NFC transport in
  Java**; the Libre-2-specific crypto and GATT UUIDs are **not** in it.
- The standard GATT CCCD `00002902-0000-1000-8000-00805f9b34fb` is present in the DEX →
  the app uses characteristic **notifications** (matches our subscribe-on-notify design).

**What the APK does NOT yield (important, honest):** the Libre 2 GATT service/characteristic
UUIDs, the NFC subcommand raw values, and the crypto constants are **absent from all
cleartext** — neither in the four DEX files nor in the readable native libs. They live in
**PairIP-packed / encrypted native code**: `libc37898.so` compresses to ratio 0.845 (high
entropy), `libdd168d.so` is 31 MB at entropy ≈8.0. Byte scans for the service-UUID tail
(`2a2ae2dbcce4`, both endiannesses) and the crypto constant (`c5a06068`) returned **zero
hits** anywhere.

**Why we did not escalate to JADX:** JADX decompiles **DEX (Java)**. The facts we need are
in **packed native** libraries, which JADX cannot read. Installing a JDK + the jadx JAR and
restarting the client would recover only the generic BLE/NFC Java classes already confirmed
by string search — not the UUIDs/constants/subcommands. Defeating PairIP's native packing is
out of scope (plan "Boundaries"). So escalation was correctly skipped.

**Consequence for G1:** the app confirmed none of the protocol values. They come from
open-source implementations instead:

| Source | What was actually checked |
| --- | --- |
| DiaBLE | Everything below was ported from it. |
| Juggluco (`81f5968`) | Its C++ cipher was compiled and compared with this library on 2,000 random inputs: BLE decryption, login payload, and FRAM in EU and US modes all match. Eight cases are kept as a test. |
| xDrip+ | CRC-16 and the serial-number encoding only. Its Libre 2 cipher is not in the files reviewed. |

DiaBLE and Juggluco both credit ivalkou/LibreTools, so they share an origin. Agreement
shows this port is faithful, not that the protocol was verified on a live sensor here.

**Not cross-checked:** the mg/dL formula (see below).

## Confirmed facts (from `docs/reference-src/DiaBLE_*.swift`)

### Constants (`Abbott`/`Libre2`, `DiaBLE_Libre2.swift`)
- `key = [0xA0C5, 0x6860, 0x0000, 0x14C6]`, `secret = 0x1b6a`.
- `usefulFunction` XOR consts: low `^ 0x4163`, high `^ 0x4344`.
- `prepareVariables` s4 const: `0x241a ^ key[3]`.

### NFC subcommand raw values (`Sensor.Subcommand`, `DiaBLE_NFC.swift:82`)
- `unlock = 0x1a`, **`activate = 0x1b`**, **`enableStreaming = 0x1e`**, `getSessionInfo = 0x1f`,
  `unknown0x1c = 0x1c`, `unknown0x1d = 0x1d` (disables BT).
- The MSP430 disassembly comment in `DiaBLE_Libre2.swift:33-39` independently corroborates:
  for subcommand `0x1e`, `y = param3 ^ param4`; else `y = 0x1b6a`.

### BLE GATT UUIDs (`Abbott.UUID`, `DiaBLE_Abbott.swift:9-28`)
- Service (advertised, Abbott custom): **`FDE3`**
- Write / BLE-login characteristic: **`F001`**
- Notify / composite-raw-data characteristic: **`F002`**
- 16-bit forms expand to the SIG base UUID `0000xxxx-0000-1000-8000-00805F9B34FB`.

### Byte-order semantics (`DiaBLE_Extensions.swift:55-68`) — CRITICAL
- `UInt16(high: UInt8, low: UInt8)` = `(high << 8) | low`. So every DiaBLE call
  `UInt16(id[5], id[4])` ⇒ first arg is the HIGH byte.
- `UInt16(Data)` / `UInt16([UInt8])` = little-endian: `bytes[0] | bytes[1] << 8`.
- `UInt32(Data)` = little-endian 4 bytes.

### Algorithms (ported exactly; see `DiaBLE_Libre2.swift`, `DiaBLE_Libre.swift`, `DiaBLE_Glucose.swift`)
- `prepareVariables`, `processCrypto`, `usefulFunction`, `prepareVariables2`,
  `decryptBLE`, `streamingUnlockPayload`, `decryptFRAM` — verbatim match to Appendix A.
- `crc16` (`DiaBLE_Libre.swift:301`): table-driven (256-entry table shown), seed `0xFFFF`,
  `crc = (crc>>8) ^ table[(crc ^ byte) & 0xFF]`, then **bit-reverse the 16-bit result**.
  Verify equals last 2 bytes of 44-byte packet over the first 42 (little-endian compare).
- `readBits(buf, byteOffset, bitOffset, bitCount)` (`DiaBLE_Libre.swift:315`): LSB-first;
  `totalBitOffset = byteOffset*8 + bitOffset + i`; collects `((buf[tbo/8] >> (tbo%8)) & 1) << i`.
- BLE 44-byte packet parse (`DiaBLE_Libre2.swift:343` `parseBLEData`): 10 records × 4 bytes:
  glucose = readBits(rec,0,0xe); rawTemp = readBits(rec,0xe,0xc) << 2;
  tempAdj = readBits(rec,0x1a,5) << 2; sign bit = readBits(rec,0x1f,1) (negate tempAdj).
  Records 0–6 = trend at minute offsets `[0,2,4,6,7,12,15]`; 7–9 = history on 15-min grid
  `id = ((wear-2)/15)*15 - 15*(i-7)`. `data[40..41]` = wear minutes (LE). `data[42..43]` = CRC16.
  Quality when `raw==0`: `DataQuality(rawTemp>>2)`, flags `((rawTemp>>2)&0x600)>>9`.

### Raw → mg/dL calibration — NEEDS FRAM (`factoryGlucose`, `DiaBLE_Glucose.swift:165`)
The BLE stream carries **raw** values. DiaBLE converts Libre-2 BLE values with
`factoryGlucose(rawGlucose, calibrationInfo)` using per-sensor `i1..i6` read from the
**decrypted FRAM** (`DiaBLE_Libre.swift:187-194`):
- `i1 = readBits(fram,2,0,3)`, `i2 = readBits(fram,2,3,0xa)`,
  `i3 = readBits(fram,0x150,0,8)` (negative if `readBits(fram,0x150,0x21,1)`),
  `i4 = readBits(fram,0x150,8,0xe)`, `i5 = readBits(fram,0x150,0x28,0xc)<<2`,
  `i6 = readBits(fram,0x150,0x34,0xc)<<2`.
- Conversion: thermistor temperature from `rawTemperature` and `i6`
  (consts `ca..cd`, `x=72500`, `y=1000`); then
  `g1 = 65*(raw - i3)/(i4 - i3)`; `g2 = 1.045^(32.5 - temp)`; `g3 = g1*g2`;
  `value = round((g3 - t1[i2-1]) / t2[i2-1])` with two fixed lookup tables `t1`,`t2`.

**Therefore:** accurate mg/dL requires the FRAM calibration captured once (NFC). Without it the library can emit only raw values. This matches the
plan's flagged limitation and is a **G2 flag / P4 verification** item.

## FRAM decrypt arg (EU vs US) — `.nl` ⇒ EU
`decryptFRAM` getArg: Libre 2 (EU) = `UInt16(info[5],info[4]) ^ 0x44`; US 14-day = `0xcadc`
for blocks `<3` or `>=40` else `UInt16(info[5],info[4])`. Package is `.nl` ⇒ **EU** ⇒ `^0x44`.

The FRAM holds three CRC-protected regions (bytes 0-23, 24-319, 320-343). The library
refuses to extract a calibration unless all three pass, because a wrong UID or patchInfo
would otherwise decrypt to a plausible-looking but wrong calibration.

Juggluco does **not** use this formula. It runs a longer pipeline that also depends on
earlier readings. Expect mg/dL here to differ from Juggluco and from Abbott's app.

### BLE login (`DiaBLE_BluetoothDelegate.swift:533-539, 655`)
- Increment the unlock count **first**, so the first login after enabling uses 1.
- Write the payload to `F001` **with response**, then subscribe to `F002`.
- The `enableTime` parameter is the streaming unlock code.
- Use the patchInfo read **when streaming was enabled** (`activeSensorInitialPatchInfo`).
  It can differ from later reads, including the one belonging to a FRAM dump.

### Supported sensors
Only security generation 1: patchInfo byte 2 in `0x30`-`0x38` or `0x70`-`0x73`. Generation 2
sensors (US Libre 2 and others) use a different login and cipher. The US 14-day sensor is
scan-only according to Juggluco's source, so it has no BLE stream.

## Reconciliation with Appendix A
The algorithms match Appendix A. It did not cover the login order, the write type or the
generation limit. **Gate G1: PASS**, with the APK contributing only architecture.
