#include <cassert>
#include <cstdio>
#include <cstring>
#include <string>

#include "telemetry_state.h"

int main() {
  moomba::TelemetryState state;

  // Empty state omits absent fields
  char buf[300];
  size_t n = state.formatTelemetryJson(buf, sizeof(buf), 1000);
  assert(n > 0 && n <= 244);
  std::string emptyJson(buf, n);
  assert(emptyJson == "{\"v\":1,\"ts\":1000,\"pgns\":0,\"fps\":0}");

  // Full 2019 Moomba Craz surf telemetry fits within 244-byte BLE MTU 247 payload
  auto& t = state.telemetry;
  t.hasDepth = true;       t.depthM = 5.62;
  t.hasDepthOffset = true; t.depthOffsetM = 0.30;
  t.hasStw = true;         t.stwMps = 5.01;
  t.hasSog = true;         t.sogMps = 5.10;
  t.hasWaterTemp = true;   t.waterTempC = 23.4;
  t.hasRoll = true;        t.rollDeg = 6.2;
  t.hasPitch = true;       t.pitchDeg = 5.8;
  t.hasRpm = true;         t.rpm = 3250;
  t.hasEngineTemp = true;  t.engineTempC = 75.5;
  t.hasOilPressure = true; t.oilPressureKpa = 358;
  t.hasBatteryV = true;    t.batteryV = 13.90;
  t.hasEngineHours = true; t.engineHours = 245.3;
  t.hasFuel = true;        t.fuelPct = 78.0;
  t.hasBallastP = true;    t.ballastP = 100;
  t.hasBallastS = true;    t.ballastS = 85;
  t.hasBallastC = true;    t.ballastC = 100;
  t.hasTabP = true;        t.tabP = 0;
  t.hasTabS = true;        t.tabS = 75;
  t.hasEngWarn = true;     t.engWarn = 0;

  // Record unknown PGN twice to verify byte-diff mask & Hz
  const uint8_t p1[8] = {0x9F, 0x99, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06};
  const uint8_t p2[8] = {0x9F, 0x99, 0x01, 0x09, 0x03, 0x04, 0x05, 0x06};
  moomba::PgnStats* s1 = state.recordPgn(130816, 42, false, p1, sizeof(p1), 1000);
  assert(s1 != nullptr);
  assert(s1->diffMask[3] == 0);
  moomba::PgnStats* s2 = state.recordPgn(130816, 42, false, p2, sizeof(p2), 2000);
  assert(s2 != nullptr);
  assert(s2->diffMask[3] == 1);
  assert(s2->diffMask[2] == 0);
  assert(state.uniquePgnCount() == 1);

  n = state.formatTelemetryJson(buf, sizeof(buf), 123456);
  std::string fullJson(buf, n);
  std::printf("Telemetry JSON (%zu bytes): %s\n", n, fullJson.c_str());
  assert(n <= 244);
  assert(fullJson.find("\"rpm\":3250") != std::string::npos);
  assert(fullJson.find("\"tsb\":75") != std::string::npos);
  assert(fullJson.find("\"pgns\":1") != std::string::npos);

  char sniffBuf[220];
  size_t sn = moomba::TelemetryState::formatPgnSniffJson(*s2, sniffBuf, sizeof(sniffBuf));
  std::string sniffJson(sniffBuf, sn);
  std::printf("Sniff JSON (%zu bytes): %s\n", sn, sniffJson.c_str());
  assert(sn <= 244);
  assert(sniffJson.find("\"known\":false") != std::string::npos);
  assert(sniffJson.find("\"diff\":\"0000000100000000\"") != std::string::npos);

  state.reset();
  assert(state.uniquePgnCount() == 0);
  assert(!state.telemetry.hasRpm);

  std::printf("ALL ESP32 TELEMETRY STATE TESTS PASSED\n");
  return 0;
}
