#pragma once

// Hardware CAN (TWAI) pins for SN65HVD230 3.3V transceiver
// Note: Remove any onboard 120-ohm termination resistor from the SN65HVD230 breakout
// before connecting to a boat's NMEA 2000 backbone (which should already read ~60 ohms).
#ifndef N2K_CAN_TX_PIN
#define N2K_CAN_TX_PIN GPIO_NUM_18
#endif

#ifndef N2K_CAN_RX_PIN
#define N2K_CAN_RX_PIN GPIO_NUM_19
#endif

// Safe passive bus watcher mode: 1 = never transmits ACK/frames onto the boat bus.
// Set to 0 only after verifying clean passive decoding and confirming bus resistance.
#ifndef N2K_LISTEN_ONLY
#define N2K_LISTEN_ONLY 1
#endif

// Set to 1 to stream simulated 2019 Moomba Craz telemetry over BLE without CAN hardware
#ifndef SIMULATE_BUS
#define SIMULATE_BUS 0
#endif

// Set to 1 to decode SAE J1939 (Indmar Raptor 6-pin diagnostic port) instead of NMEA 2000
#ifndef BUS_PROTOCOL_J1939
#define BUS_PROTOCOL_J1939 0
#endif

// BLE GATT UUIDs — must match docs/BLE_PROTOCOL.md and android-auto-app
#ifndef MOOMBA_BLE_DEVICE_NAME
#if BUS_PROTOCOL_J1939
#define MOOMBA_BLE_DEVICE_NAME     "MoombaJ1939"
#else
#define MOOMBA_BLE_DEVICE_NAME     "MoombaN2K"
#endif
#endif
#define MOOMBA_BLE_SERVICE_UUID    "4d6f6f6d-6261-4e32-4b00-000000000001"
#define MOOMBA_BLE_CHAR_TELEMETRY  "4d6f6f6d-6261-4e32-4b00-000000000002"
#define MOOMBA_BLE_CHAR_PGN_SNIFF  "4d6f6f6d-6261-4e32-4b00-000000000003"
#define MOOMBA_BLE_CHAR_CONTROL    "4d6f6f6d-6261-4e32-4b00-000000000004"

#define MOOMBA_BLE_MTU             247
#define TELEMETRY_NOTIFY_INTERVAL_MS 500
#define MAX_TRACKED_PGNS           64
#define MAX_SNIFF_BYTES            16
