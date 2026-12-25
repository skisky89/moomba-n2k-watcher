#include <cassert>
#include <cstdio>
#include <cstring>
#include <string>

#include "j1939_handlers.h"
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
  std::printf("N2K Telemetry JSON (%zu bytes): %s\n", n, fullJson.c_str());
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

  // --- SAE J1939 Indmar Raptor decoding + BAM DM1 ---
  moomba::J1939Context jctx;
  jctx.state = &state;
  jctx.mode = moomba::J1939SniffMode::Off;

  // EEC1 (61444): torque=64 (189), RPM=3250 (26000 = 0x6590 LE -> 0x90, 0x65)
  const uint8_t eec1[8] = {0xFF, 0xFF, 189, 0x90, 0x65, 0xFF, 0xFF, 0xFF};
  moomba::handleJ1939Frame(0x0CF00400UL, eec1, 8, jctx, 100);
  // EEC2 (61443): throttle=48.0% (120), load=68%
  const uint8_t eec2[8] = {0xFF, 120, 68, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};
  moomba::handleJ1939Frame(0x0CF00300UL, eec2, 8, jctx, 110);
  // ET1 (65262): coolant=75 C (115)
  const uint8_t et1[8] = {115, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};
  moomba::handleJ1939Frame(0x18FEEE00UL, et1, 8, jctx, 120);
  // EFL/P1 (65263): oil=360 kPa (90)
  const uint8_t eflp1[8] = {100, 0xFF, 0xFF, 90, 0xFF, 0xFF, 40, 0xFF};
  moomba::handleJ1939Frame(0x18FEEF00UL, eflp1, 8, jctx, 130);
  // LFE1 (65266): fuel rate=28.4 L/h (568 = 0x0238)
  const uint8_t lfe1[8] = {0x38, 0x02, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};
  moomba::handleJ1939Frame(0x18FEF200UL, lfe1, 8, jctx, 140);
  // VEP1 (65271): battery=13.90 V (278 = 0x0116)
  const uint8_t vep1[8] = {0xFF, 0xFF, 0xFF, 0xFF, 0x16, 0x01, 0x16, 0x01};
  moomba::handleJ1939Frame(0x18FEF700UL, vep1, 8, jctx, 150);
  // HOURS (65253): 360.4 h (7208 = 0x00001C28)
  const uint8_t hrs[8] = {0x28, 0x1C, 0x00, 0x00, 0xFF, 0xFF, 0xFF, 0xFF};
  moomba::handleJ1939Frame(0x18FEE500UL, hrs, 8, jctx, 160);
  // BAM DM1 (65226): 10 bytes, 2 packets: SPN 3051 FMI 11 (OC 3) + SPN 3266 FMI 5 (OC 1)
  const uint8_t bamCm[8] = {0x20, 10, 0, 2, 0xFF, 0xCA, 0xFE, 0x00};
  const uint8_t bamDt1[8] = {1, 0x10, 0x00, 0xEB, 0x0B, 0x0B, 0x03, 0xC2};
  const uint8_t bamDt2[8] = {2, 0x0C, 0x05, 0x01, 0xFF, 0xFF, 0xFF, 0xFF};
  moomba::handleJ1939Frame(0x1CECFF00UL, bamCm, 8, jctx, 170);
  moomba::handleJ1939Frame(0x1CEBFF00UL, bamDt1, 8, jctx, 180);
  moomba::handleJ1939Frame(0x1CEBFF00UL, bamDt2, 8, jctx, 190);

  assert(state.telemetry.isJ1939);
  assert(state.telemetry.rpm == 3250);
  assert(state.telemetry.torquePct == 64);
  assert(state.telemetry.engineLoadPct == 68);
  assert(state.telemetry.oilPressureKpa == 360);
  assert(state.telemetry.hasActiveDtc);
  assert(state.telemetry.dtcSpn == 3051);
  assert(state.telemetry.dtcFmi == 11);

  n = state.formatTelemetryJson(buf, sizeof(buf), 123456);
  std::string jJson(buf, n);
  std::printf("J1939 Telemetry JSON (%zu bytes): %s\n", n, jJson.c_str());
  assert(n <= 244);
  assert(jJson.find("\"bus\":\"j1939\"") != std::string::npos);
  assert(jJson.find("\"spn\":3051,\"fmi\":11") != std::string::npos);

  std::printf("ALL ESP32 TELEMETRY & J1939 TESTS PASSED\n");
  return 0;
}
