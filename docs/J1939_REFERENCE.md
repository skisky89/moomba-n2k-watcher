# Indmar Raptor SAE J1939 Reference & Dual-ESP32 Setup

On a **2019 Moomba Craz**, the **Indmar Raptor 400/440** (Ford 6.2L V8 with EControls 3G/4G/GCP ECM) uses **SAE J1939** (`250 kbps`, 29-bit extended CAN IDs) on its **6-pin engine diagnostic connector**, which is physically separate from a helm **NMEA 2000** backbone.

## Recommended Dual-Node Architecture

Because you need two physical CAN connections—and the generic SN65HVD230 boards commonly come in **2-packs**—running **two dedicated ESP32 + SN65HVD230 nodes** avoids running extra twisted-pair wire between the stern engine bay and the helm:

| Node | Physical Bus | Firmware Env | BLE Name | Default Mode |
| --- | --- | --- | --- | --- |
| **Node 1 (Helm)** | NMEA 2000 Micro-C backbone (DST810, helm devices) | `esp32dev` | `MoombaN2K` | `N2km_ListenOnly` |
| **Node 2 (Engine Bay)** | Indmar 6-pin diagnostic connector (EControls J1939) | `esp32dev-j1939` | `MoombaJ1939` | `TWAI_MODE_LISTEN_ONLY` |

Both nodes advertise the same GATT service UUID (`4d6f6f6d-6261-4e32-4b00-000000000001`).

> **Note on current Android app:** The companion app connects to one BLE peripheral at a time (whichever advertises `4d6f6f6d-6261-4e32-4b00-000000000001` first). Dual simultaneous GATT connections (merging helm NMEA 2000 + engine J1939 live into one screen) can be layered cleanly on top of the `bus` tag once both nodes are online.

## Indmar 6-Pin Diagnostic Connector (Verify Before Wiring!)

Reported on TheMalibuCrew (`topic/72650`) for MEFI-5/6 and EControls marine harnesses:

| Pin | Function | Connect to ESP32 / SN65HVD230 |
| --- | --- | --- |
| `A` | `+12V` | Fused `12V → 5V` buck converter → ESP32 `5V/VIN` |
| `B` | `GND` | Common `GND` |
| `C` | `CAN-H` | `SN65HVD230 CANH` |
| `D` | `CAN-L` | `SN65HVD230 CANL` |
| `E` | `N/C` | Unused |
| `F` | Cruise jumper | Leave unconnected (verify on your harness) |

**Safety checks:**
1. Verify `12V` / `GND` polarity with a multimeter before powering your buck converter.
2. Measure `CAN-H` ↔ `CAN-L` resistance (ignition OFF) — confirm ~60 Ω on the engine harness.
3. Remove the onboard **120 Ω SMD resistor (`121`)** from the SN65HVD230 board before connecting to the boat.
4. Keep `N2K_LISTEN_ONLY=1` (default) for passive monitoring.

## Best-Guess Indmar / EControls J1939 PGNs

| PGN (Dec / Hex) | Name | Key Signals / SPNs | Notes |
| --- | --- | --- | --- |
| `61444` (`0xF004`) | `EEC1` | SPN 190 RPM (`0.125 rpm/bit`), SPN 513 % Torque (`-125%`) | Periodic |
| `61443` (`0xF003`) | `EEC2` | SPN 91 Throttle (`0.4%/bit`), SPN 92 Load (`1%/bit`) | Periodic |
| `65262` (`0xFEEE`) | `ET1` | SPN 110 Coolant Temp (`-40°C`), SPN 175 Oil Temp | Periodic |
| `65263` (`0xFEEF`) | `EFL/P1` | SPN 100 Oil Press (`4 kPa/bit`), SPN 94 Fuel Press | Periodic |
| `65266` (`0xFEF2`) | `LFE1` | SPN 183 Fuel Rate (`0.05 L/h/bit`) | Great for GPH tracking |
| `65271` (`0xFEF7`) | `VEP1` | SPN 168 Battery Volt (`0.05 V/bit`) | Periodic |
| `65253` (`0xFEE5`) | `HOURS` | SPN 247 Engine Hours (`0.05 h/bit`) | May require `59904` request |
| `65257` (`0xFEE9`) | `LFC` | Trip / Total Fuel Used (`0.5 L/bit`) | May require `59904` request |
| `65270` (`0xFEF6`) | `IC1` | Boost (`2 kPa/bit`), Intake Temp (`-40°C`) | Periodic |
| `65265` (`0xFEF1`) | `CCVS1` | Speed (SPN 84) | Zero Off / cruise check |
| `65226` (`0xFECA`) | `DM1` | Active DTCs (lamp + SPN/FMI/OC) | Multi-frame BAM if >1 fault |
| `65227` (`0xFECB`) | `DM2` | Stored DTCs | Request via `59904` |
| `61184` (`0xEF00`) | `PROPA` | EControls / OEM proprietary | Watch with sniffer |

## Known Indmar Raptor O2 / Catalyst Fault Codes

| Code | Meaning |
| --- | --- |
| `SPN 3050 FMI 11` | Bank 1 Catalyst Inactive |
| `SPN 3051 FMI 11` | Bank 2 Catalyst Inactive |
| `SPN 3256 FMI 5` | Bank 1 O2 Sensor |
| `SPN 3266 FMI 5` | Bank 2 Post-Cat O2 Sensor (P/N `596100`, cylinders 5–8 / starboard on V-drive) |
| `SPN 4236` / `4238 FMI 0` | Short-Term O2 Fuel Trim above normal (pre-cat) |
| `SPN 1324 FMI 31` | Cylinder 2 Catalyst-Damaging Misfire |

## Flash & Simulate Commands

```bash
# Python J1939 simulator with active Bank 2 catalyst + O2 DTCs (multi-frame BAM DM1)
python3 bus-watcher/watcher.py --protocol j1939 --source sim --scenario fault --tcp-port 2000

# Live SocketCAN J1939 capture
python3 bus-watcher/watcher.py --protocol j1939 --source socketcan --interface can0 --log raptor.jsonl

# ESP32 J1939 firmware (bench simulator / real Listen-Only node)
pio run -d esp32-gateway -e esp32dev-j1939-sim -t upload
pio run -d esp32-gateway -e esp32dev-j1939 -t upload
```
