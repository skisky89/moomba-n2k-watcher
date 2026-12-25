# Moomba Craz NMEA 2000 Bus Watcher & Android Auto Display

A complete toolkit for sniffing, decoding, simulating, and displaying NMEA 2000 telemetry from a **2019 Moomba Craz** (Indmar Raptor engine, Airmar DST810 triducer, ballast tanks, surf plates, and unknown/proprietary Moomba PGNs) on **The Captain** 7" waterproof touchscreen via **wireless Android Auto**.

## Why Bluetooth Low Energy (BLE) Instead of Wi-Fi?

The Captain's PhoneLink uses **Wi-Fi Direct / local Wi-Fi** alongside Bluetooth to run **wireless Android Auto** and **wireless Apple CarPlay**. A Wi-Fi-only NMEA 2000 gateway forces your phone to disconnect from either the boat telemetry or The Captain. Using **BLE GATT** lets your phone stay connected to:
1. **MoombaN2K BLE Gateway** (ESP32 or Raspberry Pi) for live 2 Hz telemetry & raw PGN sniffing.
2. **The Captain** over wireless Android Auto (Wi-Fi + Bluetooth audio/control) at the same time.

## Architecture

```mermaid
flowchart LR
    subgraph Boat["2019 Moomba Craz NMEA 2000 Backbone (250 kbps CAN)"]
        DST["Airmar DST810\nDepth / STW / Temp / Heel / Pitch"]
        ENG["Indmar Raptor ECU\nPGN 127488 / 127489"]
        MISC["Ballast / Fuel / Surf Tabs\nUnknown Moomba PGNs"]
    end

    subgraph Gateway["Bus Watcher & BLE Bridge (Choose One)"]
        ESP["ESP32 + SN65HVD230\n(Recommended, ~$8–15)\nTWAI Listen-Only"]
        PI["Raspberry Pi + SocketCAN\n(PiCAN-M / USB CANable)\nPython watcher.py"]
    end

    subgraph Phone["Android Phone"]
        APP["Moomba N2K App\nBLE / TCP / Demo"]
    end

    subgraph Dash["The Captain 7\" Screen"]
        AA["Wireless Android Auto\nDashboard / Engine / PGNs"]
    end

    Boat -->|"Micro-C Drop Cable\nCAN-H / CAN-L"| Gateway
    ESP -->|"BLE GATT (2 Hz JSON\nMTU 247)"| APP
    PI -->|"BLE GATT or\nTCP :2000 (Bench)"| APP
    APP -->|"Wireless Android Auto\n(Car App Library)"| AA
```

## Repository Layout

| Directory | Purpose |
| --- | --- |
| [`docs/HARDWARE_COMPARISON.md`](docs/HARDWARE_COMPARISON.md) | ESP32 + SN65HVD230 vs. Raspberry Pi + SocketCAN comparison, boat wiring & safety checklist |
| [`docs/J1939_REFERENCE.md`](docs/J1939_REFERENCE.md) | Dual-ESP32 setup & Indmar Raptor SAE J1939 PGN/SPN lookup (including O2/catalyst DTCs) |
| [`docs/BLE_PROTOCOL.md`](docs/BLE_PROTOCOL.md) | Shared BLE GATT UUIDs, compact JSON schema (`v=1`), units, and TCP bench framing |
| [`bus-watcher/`](bus-watcher/) | Zero-dependency Python 3.12 NMEA 2000 & SAE J1939 simulator, PGN/DM1 decoder, sniffer, byte-diff tool, JSONL recorder/replayer, Linux SocketCAN reader, and TCP bridge |
| [`esp32-gateway/`](esp32-gateway/) | PlatformIO firmware for ESP32 + SN65HVD230 (`MoombaN2K` helm node & `MoombaJ1939` Indmar engine node), Listen-Only safe mode by default, plus `-DSIMULATE_BUS=1` bench modes |
| [`android-auto-app/`](android-auto-app/) | Kotlin Android app with **Android Auto** (`androidx.car.app:app:1.7.0`) telemetry dashboard, engine detail (with Indmar SPN/FMI DTC decoding), live PGN watcher, and dark marine phone companion UI |

## Quickstart (Simulated Bus — No Hardware Required)

### 1. Run the Python NMEA 2000 / SAE J1939 Bus Watcher & Simulator

```bash
# NMEA 2000 helm bus simulator
python3 bus-watcher/watcher.py --source sim --scenario cycle --tcp-port 2000

# Indmar Raptor SAE J1939 engine simulator (with active Bank 2 catalyst + O2 DTCs)
python3 bus-watcher/watcher.py --protocol j1939 --source sim --scenario fault --tcp-port 2000
```

Try other modes:
```bash
# Surf starboard scenario, show only unknown/proprietary Moomba PGNs
python3 bus-watcher/watcher.py --source sim --scenario surf --only-unknown

# Record a session to JSONL and replay it later
python3 bus-watcher/watcher.py --source sim --scenario shallow --duration 10 --log cove.jsonl
python3 bus-watcher/watcher.py --source replay --replay-file cove.jsonl

# Live Raspberry Pi SocketCAN bus (after bringing up can0 at 250 kbps)
python3 bus-watcher/watcher.py --source socketcan --interface can0
python3 bus-watcher/watcher.py --protocol j1939 --source socketcan --interface can0
```

### 2. Connect the Android Auto App to the Simulator

1. Build & install the app from `android-auto-app/`:
   ```bash
   gradle -p android-auto-app assembleDebug
   adb install -r android-auto-app/app/build/outputs/apk/debug/app-debug.apk
   ```
2. Forward the TCP simulator port over USB (or enter your laptop's LAN IP in the app):
   ```bash
   adb reverse tcp:2000 tcp:2000
   ```
3. Open **Moomba N2K** on your phone, tap **TCP Simulator** (or **Built-in Demo** to test without a PC), and launch the app on Android Auto (or Google's Desktop Head Unit emulator).

### 3. Build & Flash the ESP32 Gateway Nodes (When Hardware Arrives)

```bash
# Node 1: NMEA 2000 helm bus (bench simulator / real Listen-Only node)
pio run -d esp32-gateway -e esp32dev-sim -t upload
pio run -d esp32-gateway -e esp32dev -t upload

# Node 2: Indmar Raptor SAE J1939 6-pin port (bench simulator / real Listen-Only node)
pio run -d esp32-gateway -e esp32dev-j1939-sim -t upload
pio run -d esp32-gateway -e esp32dev-j1939 -t upload
```

## Running Automated Tests

```bash
# Python NMEA 2000 decoder, Fast-Packet, sniffer, simulator & TCP bridge tests
python3 -m unittest discover -s bus-watcher/tests -v

# ESP32 C++ telemetry state & JSON MTU unit tests
g++ -std=c++17 -Wall -Wextra -Iesp32-gateway/include -Iesp32-gateway/src \
  esp32-gateway/test/test_telemetry_state.cpp -o /tmp/test_esp32 && /tmp/test_esp32 && rm /tmp/test_esp32

# Android unit tests & debug APK build
gradle -p android-auto-app testDebugUnitTest assembleDebug
```
