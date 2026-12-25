#include <Arduino.h>
#include <cmath>
#include <cstring>

#include "ble_service.h"
#include "config.h"
#include "telemetry_state.h"

#if !SIMULATE_BUS
#include <NMEA2000_esp32_twai.h>
#include "n2k_handlers.h"
tNMEA2000_esp32_twai NMEA2000(N2K_CAN_TX_PIN, N2K_CAN_RX_PIN);
#endif

static moomba::TelemetryState g_state;
static moomba::BleGateway g_ble;
static uint32_t g_lastTelemetryMs = 0;

#if !SIMULATE_BUS
static moomba::SniffCallbackContext g_ctx;

static void onSniffEmit(const char* json, size_t len) {
  g_ble.notifySniff(json, len);
  Serial.println(json);
}

static void onN2kMessage(const tN2kMsg& msg) {
  moomba::handleN2kMsg(msg, g_ctx, millis());
}
#endif

static void onBleControl(const char* cmd) {
  Serial.printf("[CTRL] %s\n", cmd);
  if (std::strcmp(cmd, "reset") == 0) {
    g_state.reset();
  }
#if !SIMULATE_BUS
  else if (std::strcmp(cmd, "sniff:on") == 0) {
    g_ctx.mode = moomba::SniffMode::All;
  } else if (std::strcmp(cmd, "sniff:off") == 0) {
    g_ctx.mode = moomba::SniffMode::Off;
  } else if (std::strcmp(cmd, "sniff:unknown") == 0) {
    g_ctx.mode = moomba::SniffMode::UnknownOnly;
  }
#endif
}

#if SIMULATE_BUS
static void updateSimulatedBus(uint32_t nowMs) {
  const float t = static_cast<float>(nowMs) / 1000.0f;
  const float w = std::sin(t * 0.7f);
  moomba::BoatTelemetry& b = g_state.telemetry;
  b.hasDepth = true;       b.depthM = 5.6 + 0.4 * w;
  b.hasDepthOffset = true; b.depthOffsetM = 0.30;
  b.hasStw = true;         b.stwMps = 5.01 + 0.1 * w;
  b.hasSog = true;         b.sogMps = 5.08 + 0.1 * w;
  b.hasWaterTemp = true;   b.waterTempC = 23.4;
  b.hasRoll = true;        b.rollDeg = 6.5 + 0.4 * w;
  b.hasPitch = true;       b.pitchDeg = 6.0 + 0.3 * w;
  b.hasRpm = true;         b.rpm = static_cast<int>(3250 + 50 * w);
  b.hasEngineTemp = true;  b.engineTempC = 75.5;
  b.hasOilPressure = true; b.oilPressureKpa = 358;
  b.hasBatteryV = true;    b.batteryV = 13.9;
  b.hasEngineHours = true; b.engineHours = 245.3 + t / 3600.0;
  b.hasFuel = true;        b.fuelPct = 78.0;
  b.hasBallastP = true;    b.ballastP = 100;
  b.hasBallastS = true;    b.ballastS = 85;
  b.hasBallastC = true;    b.ballastC = 100;
  b.hasTabP = true;        b.tabP = 0;
  b.hasTabS = true;        b.tabS = 75;
  b.hasEngWarn = true;     b.engWarn = 0;

  const uint8_t fakePayload[8] = {
      0x9F, 0x99, 0x08, 0x00, 0x4B, static_cast<uint8_t>((nowMs / 500) & 0xFF), 0x00, 0xA5};
  g_state.recordPgn(130816, 42, false, fakePayload, sizeof(fakePayload), nowMs);
}
#endif

void setup() {
  Serial.begin(115200);
  delay(200);
  Serial.println("\n=== MoombaN2K ESP32 BLE Gateway ===");

  g_ble.begin(onBleControl);
  Serial.printf("BLE advertising as '%s' (%s)\n", MOOMBA_BLE_DEVICE_NAME, MOOMBA_BLE_SERVICE_UUID);

#if SIMULATE_BUS
  Serial.println("Mode: SIMULATE_BUS (bench test without SN65HVD230)");
#else
  g_ctx.state = &g_state;
  g_ctx.mode = moomba::SniffMode::UnknownOnly;
  g_ctx.onSniffJson = onSniffEmit;

  NMEA2000.SetN2kCANReceiveFrameBufSize(250);
  NMEA2000.SetMode(N2K_LISTEN_ONLY ? tNMEA2000::N2km_ListenOnly : tNMEA2000::N2km_NodeOnly);
  NMEA2000.SetMsgHandler(onN2kMessage);
  NMEA2000.Open();
  Serial.printf("TWAI open: TX=%d RX=%d ListenOnly=%d\n",
                static_cast<int>(N2K_CAN_TX_PIN),
                static_cast<int>(N2K_CAN_RX_PIN),
                static_cast<int>(N2K_LISTEN_ONLY));
#endif
}

void loop() {
  const uint32_t nowMs = millis();

#if SIMULATE_BUS
  if (nowMs - g_lastTelemetryMs >= TELEMETRY_NOTIFY_INTERVAL_MS) {
    updateSimulatedBus(nowMs);
  }
#else
  NMEA2000.ParseMessages();
#endif

  if (nowMs - g_lastTelemetryMs >= TELEMETRY_NOTIFY_INTERVAL_MS) {
    g_lastTelemetryMs = nowMs;
    char jsonBuf[245];
    const size_t len = g_state.formatTelemetryJson(jsonBuf, sizeof(jsonBuf), nowMs);
    if (len > 0) {
      g_ble.notifyTelemetry(jsonBuf, len);
      if (SIMULATE_BUS) {
        Serial.println(jsonBuf);
      }
    }
  }
  delay(2);
}
