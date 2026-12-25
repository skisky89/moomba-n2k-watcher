# Hardware Comparison & Boat Wiring Guide

This guide helps you pick between **ESP32 + SN65HVD230** and **Raspberry Pi + SocketCAN** for a **2019 Moomba Craz** paired with **The Captain** 7" waterproof touchscreen (`theCaptainM.pdf`).

## Key Constraint: The Captain & Wireless Android Auto

From *The Captain Installation and User Manual* (Version 1.0, Section 4.2):
- Power input: **9V–16V DC** (~0.45 A at 12 V).
- Connectivity: **Built-in GPS**, **Bluetooth**, and **PhoneLink (wireless Apple CarPlay & Android Auto)**.
- **No physical NMEA 2000 port.**

Because wireless Android Auto / CarPlay uses your phone's **Wi-Fi** interface for high-bandwidth screen projection, a **Wi-Fi-only NMEA 2000 gateway** (like a standard AP-mode ESP32 Wi-Fi bridge) creates a conflict on most phones: you can't stay joined to both the gateway Wi-Fi and The Captain's wireless Android Auto at the same time.

**Solution:** Use **Bluetooth Low Energy (BLE)** to stream NMEA 2000 telemetry from the boat gateway to your phone, leaving Wi-Fi completely free for wireless Android Auto to The Captain. Both hardware options below support BLE — and the ESP32 does it natively with almost zero power draw and instant boot.

## Side-by-Side Comparison

| Criteria | ESP32 + SN65HVD230 (Recommended) | Raspberry Pi + SocketCAN |
| --- | --- | --- |
| **Approx. Cost** | **~$8–$15** (ESP32 DevKit + SN65HVD230 + buck converter) | **$70–$180** (Pi 4/5 + PiCAN-M HAT ~$100–$120, or ~$25 USB CANable) |
| **Boot Time (key on)** | **< 1 second** | 15–30 seconds |
| **Hard Power-Off Safety** | **Safe** — turning off the boat battery switch will never corrupt firmware | **SD card corruption risk** without a UPS HAT / read-only overlay FS |
| **Current Draw (12 V)** | ~20–40 mA (0.3–0.5 W) | ~400–1000 mA (5–10 W) |
| **BLE Support** | Native (`NimBLE-Arduino`, ultra-low latency) | Via BlueZ / `bless` (`bus-watcher/ble_bridge.py`) |
| **Wi-Fi / Web UI** | Optional (AP/STA) | Full **Signal K** / **OpenPlotter** server & browser gauges |
| **Data Logging** | Serial / optional SD card module | Huge local storage (SQLite / InfluxDB / Grafana / `.jsonl`) |
| **CAN Interface** | Built-in TWAI controller + external 3.3 V transceiver | Linux `can0` (`ip link set can0 up type can bitrate 250000`) |
| **Best For** | Permanent, install-and-forget helm gateway + Android Auto | Deep reverse-engineering, Signal K, Home Assistant at dock |

### Recommendation

- **Start with the ESP32 + SN65HVD230** for permanent installation in your 2019 Moomba Craz. It boots instantly when you turn on the battery/ignition switch, survives hard shutoffs, sips < 40 mA, and feeds our Android Auto app cleanly over BLE.
- **Keep a USB CANable (~$20–$30) or Pi** handy if you want a laptop/Pi bench rig for long-term `.jsonl` logging or running Signal K while docked.

## Pre-Install Electrical Checklist (CRITICAL)

Before connecting **any** new node to your boat's NMEA 2000 backbone:

1. **Backbone Resistance Check (Power OFF)**
   - Turn OFF the boat battery switch and verify 0 V on the NMEA 2000 power wire.
   - Set a multimeter to Ohms (Ω) and measure across **CAN-H (White)** and **CAN-L (Blue)** at an open Micro-C tee.
   - **Expected reading: ~60 Ω** (two 120 Ω terminators in parallel, one at each end of the backbone).
   - If you read **~120 Ω**, one terminator is missing. If you read **~40 Ω**, there are **three** 120 Ω terminators on the bus.

2. **Watch Out for Onboard 120 Ω Termination Resistors on SN65HVD230 Boards!**
   - Many inexpensive green/blue **SN65HVD230** breakout boards include a **120 Ω resistor (`R2` or `121` SMD)** soldered between `CANH` and `CANL` for bench testing.
   - **On a boat backbone, you MUST remove/desolder that 120 Ω resistor** (or snip the trace/jumper). Leaving it on creates a third terminator (~40 Ω), degrading signal integrity across your Indmar ECU, DST810, and gauges.
   - Verify with your multimeter that your detached SN65HVD230 board reads **high impedance / open circuit** (or several kΩ) between CAN-H and CAN-L before plugging it into the boat.

3. **Power Supply & Grounding**
   - NMEA 2000 backbone carries **12 V DC** (Red = +12 V `NET-S`, Black = GND `NET-C`).
   - Do **not** feed 12 V directly into the ESP32 `3V3` or `5V` pin. Use an automotive-rated **12 V → 5 V (or 3.3 V) buck converter** with an inline 1 A fuse.
   - Note that **The Captain** manual specifies a **9 V–16 V DC** input; sharing the same switched accessory circuit works cleanly with a properly fused buck converter for the ESP32.
   - **Check LEN (Load Equivalency Number):** NMEA 2000 defines `1 LEN = 50 mA`. An ESP32 + SN65HVD230 is roughly `1–2 LEN` (keep total backbone drop small; use a fused tap off the helm bus bar if needed).

4. **Safe First Plug-In: Listen-Only Mode**
   - Our ESP32 firmware sets `N2K_LISTEN_ONLY=1` (`N2km_ListenOnly`) by default.
   - In Listen-Only mode, the TWAI controller **never transmits ACK or data frames** onto the bus, so it cannot interfere with engine control, steering, AutoWake, or the DST810 while you verify frames.
   - Standard **NMEA 2000 Micro-C** drop cable pinout:
     - **Pin 1 (Shield / Drain):** Bare wire (leave floating on small drop or follow backbone shield ground)
     - **Pin 2 (NET-S / +12 V):** Red
     - **Pin 3 (NET-C / GND):** Black
     - **Pin 4 (NET-H / CAN-H):** White → `CANH` on SN65HVD230
     - **Pin 5 (NET-L / CAN-L):** Blue → `CANL` on SN65HVD230

5. **ESP32 Default Wiring (`esp32-gateway/include/config.h`)**
   - `ESP32 GPIO 18 (TX)` → `SN65HVD230 CTX / TXD`
   - `ESP32 GPIO 19 (RX)` → `SN65HVD230 CRX / RXD`
   - `ESP32 3V3` → `SN65HVD230 VCC` (**MUST be 3.3 V, never 5 V!**)
   - `ESP32 GND` → `SN65HVD230 GND`

6. **Raspberry Pi SocketCAN Quick Setup**
   ```bash
   sudo apt-get install -y can-utils
   sudo ip link set can0 up type can bitrate 250000 listen-only on
   candump can0
   ```
   Then run our Python watcher:
   ```bash
   python3 bus-watcher/watcher.py --source socketcan --interface can0 --log moomba_$(date +%Y%m%d).jsonl
   ```

## Reverse-Engineering 2019 Moomba Craz PGNs

Your 2019 Moomba Craz likely broadcasts standard PGNs from the Indmar Raptor ECU and Airmar DST810 (`127488`, `127489`, `128267`, `128259`, `130310`/`130311`/`130316`, `127257`, `127505`, `130576`), plus proprietary/manufacturer-specific PGNs (e.g., `65280–65535`, `126720`, `130816–131071`) for ballast pumps, Moomba Flow surf plates, or AutoWake state.

Use the watcher's **changed-byte diff mask** to spot them:
```bash
python3 bus-watcher/watcher.py --source socketcan --interface can0 --only-unknown --log unknown.jsonl
```
Toggle one boat control at a time (e.g., fill port ballast, deploy surf tab, change cruise speed) and watch which bytes flip in real time (`*` markers in the terminal, `diff` mask in BLE/TCP JSON).
