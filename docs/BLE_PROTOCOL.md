# Shared BLE GATT & TCP Bench Protocol (`v1`)

All three components in this repository—`bus-watcher/`, `esp32-gateway/`, and `android-auto-app/`—share the exact UUIDs, framing, and canonical SI units specified below.

## BLE GATT Service

- **Advertised Device Name:** `MoombaN2K`
- **Recommended ATT MTU:** `247` bytes minimum (ESP32 calls `NimBLEDevice::setMTU(255)`; Android calls `gatt.requestMtu(247)`). The compact telemetry JSON is designed to fit inside a single 244-byte notification payload without fragmentation.

| Role | UUID | Properties | Rate / Notes |
| --- | --- | --- | --- |
| **Service** | `4d6f6f6d-6261-4e32-4b00-000000000001` | Primary | ASCII prefix spells `MoombaN2K` |
| **Telemetry Snapshot** | `4d6f6f6d-6261-4e32-4b00-000000000002` | `NOTIFY`, `READ` | 2 Hz (every 500 ms), UTF-8 JSON |
| **Raw PGN Sniffer** | `4d6f6f6d-6261-4e32-4b00-000000000003` | `NOTIFY` | On-demand when sniff mode enabled |
| **Control** | `4d6f6f6d-6261-4e32-4b00-000000000004` | `WRITE`, `WRITE_NR` | Plaintext commands |

### Control Commands

| Command | Effect |
| --- | --- |
| `sniff:on` | Stream all observed PGN summaries on the Raw PGN Sniffer characteristic |
| `sniff:off` | Stop Raw PGN Sniffer notifications (saves BLE airtime) |
| `sniff:unknown` | Stream only unknown/proprietary PGNs (for Moomba reverse-engineering) |
| `reset` | Clear discovered PGN statistics & byte-diff baselines |

## Telemetry Snapshot JSON (`...0002`)

Always sent in **canonical SI / wire units**. The Android app converts values to Imperial (`ft`, `mph`, `°F`, `psi`) or Metric (`m`, `kt`, `°C`, `kPa`). Unavailable / unreceived fields are **omitted** rather than sent as `null` to stay under the 244-byte MTU ceiling.

```json
{"v":1,"ts":123456,"d":5.62,"do":0.30,"stw":5.01,"sog":5.10,"wt":23.4,"rol":6.2,"pit":5.8,"rpm":3250,"et":75.5,"op":358,"bv":13.9,"eh":245.3,"fl":78.0,"bp":100,"bs":85,"bc":100,"tp":0,"tsb":75,"engw":0,"pgns":14,"fps":42}
```

| Key | Unit | Description | Source PGN(s) |
| --- | --- | --- | --- |
| `v` | int | Protocol version (`1`) | — |
| `ts` | ms | Gateway uptime timestamp | — |
| `d` | m | Water depth below transducer | `128267` (DST810) |
| `do` | m | Transducer offset (+ to waterline, - to keel) | `128267` (DST810) |
| `stw` | m/s | Speed through water | `128259` (DST810) |
| `sog` | m/s | Speed over ground | `128259`, `129026` |
| `wt` | °C | Water temperature | `130310`, `130311`, `130316` (DST810) |
| `rol` | deg | Roll / heel (+ starboard down) | `127257` (DST810) |
| `pit` | deg | Pitch / trim (+ bow up) | `127257` (DST810) |
| `rpm` | rpm | Engine speed | `127488` (Indmar Raptor) |
| `et` | °C | Engine coolant temperature | `127489` (Indmar Raptor) |
| `op` | kPa | Engine oil pressure | `127489` (Indmar Raptor) |
| `bv` | V | Alternator / house battery voltage | `127489`, `127508` |
| `eh` | hr | Total engine hours | `127489` |
| `engw` | bitmask | Engine discrete status 1 warning bits (low oil, over-temp, check engine, etc.) | `127489` |
| `fl` | % | Fuel tank level (0–100) | `127505` (fluid type `0`) |
| `bp` | % | Port ballast level (0–100) | `127505` (type `1`/`5`, inst `0`) |
| `bs` | % | Starboard ballast level (0–100) | `127505` (type `1`/`5`, inst `1`) |
| `bc` | % | Center ballast level (0–100) | `127505` (type `1`/`5`, inst `2`) |
| `tp` | % | Port trim tab / surf plate (0–100) | `130576` |
| `tsb` | % | Starboard trim tab / surf plate (0–100) | `130576` |
| `bus` | string | Optional source bus tag (`"j1939"` on J1939 nodes; omitted on N2K) | Node config |
| `fr` | L/h | Instantaneous fuel rate (J1939 `LFE1`) | `65266` |
| `eld` | % | Engine percent load (J1939 `EEC2`) | `61443` |
| `trq` | % | Actual engine percent torque (J1939 `EEC1`) | `61444` |
| `thr` | % | Throttle / accelerator position (J1939 `EEC2`) | `61443` |
| `spn` | int | First active DM1 fault SPN (e.g., `3051` Bank 2 Catalyst) | `65226` |
| `fmi` | int | First active DM1 fault FMI (e.g., `11`) | `65226` |
| `pgns` | int | Unique PGNs observed since boot/reset | Bus tracker |
| `fps` | int | CAN frames per second | Bus tracker |

## Raw PGN Sniffer JSON (`...0003`)

```json
{"pgn":130816,"src":42,"known":false,"hz":2.0,"hex":"9f99010203040506","diff":"0000010000000000"}
```

- `pgn`: Decoded 18-bit NMEA 2000 PGN number.
- `src`: Source address (`0–253`).
- `known`: `true` if recognized by the gateway decoder registry, `false` if unknown/proprietary.
- `hz`: Observed frame rate for `(src, pgn)`.
- `hex`: Latest payload bytes as lowercase hex (truncated to first 16 bytes for BLE MTU safety on large Fast-Packets).
- `diff`: Per-byte change mask (`01` = byte changed from prior sample, `00` = unchanged).

## TCP Bench Bridge Framing (Port `2000`)

When running `bus-watcher/watcher.py --tcp-port 2000` (for testing the Android Auto app without BLE hardware via `adb reverse tcp:2000 tcp:2000` or LAN Wi-Fi), each message is one UTF-8 JSON line terminated by `\n`:

```json
{"type":"telemetry","data":{"v":1,"ts":123456,"d":5.62,"stw":5.01,...}}
{"type":"pgn","data":{"pgn":130816,"src":42,"known":false,"hz":2.0,"hex":"9f99010203040506","diff":"0000010000000000"}}
```

Clients may also send newline-terminated control commands (`sniff:on\n`, `sniff:off\n`, `sniff:unknown\n`, `reset\n`) back over the same TCP socket.
