#pragma once

#include <cmath>
#include <N2kMessages.h>
#include <NMEA2000.h>

#include "telemetry_state.h"

namespace moomba {

enum class SniffMode { Off, All, UnknownOnly };

struct SniffCallbackContext {
  TelemetryState* state = nullptr;
  SniffMode mode = SniffMode::Off;
  void (*onSniffJson)(const char* json, size_t len) = nullptr;
};

inline bool isKnownMoombaPgn(unsigned long pgn) {
  switch (pgn) {
    case 59392UL:
    case 59904UL:
    case 60928UL:
    case 126996UL:
    case 127257UL:
    case 127488UL:
    case 127489UL:
    case 127505UL:
    case 127508UL:
    case 128259UL:
    case 128267UL:
    case 129025UL:
    case 129026UL:
    case 129029UL:
    case 130310UL:
    case 130311UL:
    case 130316UL:
    case 130576UL:
      return true;
    default:
      return false;
  }
}

inline double radToDeg(double r) { return r * (180.0 / 3.14159265358979323846); }
inline double kelvinToC(double k) { return k - 273.15; }

inline void handleN2kMsg(const tN2kMsg& msg, SniffCallbackContext& ctx, uint32_t nowMs) {
  if (ctx.state == nullptr) return;
  BoatTelemetry& t = ctx.state->telemetry;
  const bool known = isKnownMoombaPgn(msg.PGN);

  PgnStats* stats = ctx.state->recordPgn(
      static_cast<uint32_t>(msg.PGN),
      static_cast<uint8_t>(msg.Source),
      known,
      msg.Data,
      static_cast<size_t>(msg.DataLen),
      nowMs);

  unsigned char sid = 0;
  unsigned char inst = 0;

  switch (msg.PGN) {
    case 128267UL: {  // Water Depth (DST810)
      double depth = N2kDoubleNA, offset = N2kDoubleNA, range = N2kDoubleNA;
      if (ParseN2kWaterDepth(msg, sid, depth, offset, range)) {
        if (!N2kIsNA(depth)) { t.hasDepth = true; t.depthM = depth; }
        if (!N2kIsNA(offset)) { t.hasDepthOffset = true; t.depthOffsetM = offset; }
      }
      break;
    }
    case 128259UL: {  // Speed, Water Referenced (DST810)
      double stw = N2kDoubleNA, sog = N2kDoubleNA;
      tN2kSpeedWaterReferenceType swrt;
      if (ParseN2kBoatSpeed(msg, sid, stw, sog, swrt)) {
        if (!N2kIsNA(stw)) { t.hasStw = true; t.stwMps = stw; }
        if (!N2kIsNA(sog)) { t.hasSog = true; t.sogMps = sog; }
      }
      break;
    }
    case 130310UL: {  // Environmental Parameters (Legacy)
      double waterTemp = N2kDoubleNA, airTemp = N2kDoubleNA, atmPress = N2kDoubleNA;
      if (ParseN2kOutsideEnvironmentalParameters(msg, sid, waterTemp, airTemp, atmPress)) {
        if (!N2kIsNA(waterTemp)) { t.hasWaterTemp = true; t.waterTempC = kelvinToC(waterTemp); }
      }
      break;
    }
    case 130311UL: {  // Environmental Parameters
      tN2kTempSource tempSrc;
      tN2kHumiditySource humSrc;
      double temp = N2kDoubleNA, hum = N2kDoubleNA, atmPress = N2kDoubleNA;
      if (ParseN2kEnvironmentalParameters(msg, sid, tempSrc, temp, humSrc, hum, atmPress)) {
        if (tempSrc == N2kts_SeaTemperature && !N2kIsNA(temp)) {
          t.hasWaterTemp = true;
          t.waterTempC = kelvinToC(temp);
        }
      }
      break;
    }
    case 130316UL: {  // Temperature, Extended Range
      tN2kTempSource tempSrc;
      double actual = N2kDoubleNA, setTemp = N2kDoubleNA;
      if (ParseN2kTemperatureExt(msg, sid, inst, tempSrc, actual, setTemp)) {
        if (tempSrc == N2kts_SeaTemperature && !N2kIsNA(actual)) {
          t.hasWaterTemp = true;
          t.waterTempC = kelvinToC(actual);
        }
      }
      break;
    }
    case 127257UL: {  // Attitude (DST810)
      double yaw = N2kDoubleNA, pitch = N2kDoubleNA, roll = N2kDoubleNA;
      if (ParseN2kAttitude(msg, sid, yaw, pitch, roll)) {
        if (!N2kIsNA(pitch)) { t.hasPitch = true; t.pitchDeg = radToDeg(pitch); }
        if (!N2kIsNA(roll)) { t.hasRoll = true; t.rollDeg = radToDeg(roll); }
      }
      break;
    }
    case 127488UL: {  // Engine Rapid Update (Indmar Raptor)
      double speed = N2kDoubleNA, boost = N2kDoubleNA;
      int8_t trim = 0;
      if (ParseN2kEngineParamRapid(msg, inst, speed, boost, trim)) {
        if (!N2kIsNA(speed)) { t.hasRpm = true; t.rpm = static_cast<int>(std::lround(speed)); }
      }
      break;
    }
    case 127489UL: {  // Engine Dynamic Parameters (Fast-Packet, Indmar Raptor)
      double oilP = N2kDoubleNA, oilT = N2kDoubleNA, coolT = N2kDoubleNA;
      double altV = N2kDoubleNA, fuelR = N2kDoubleNA, hours = N2kDoubleNA;
      double coolP = N2kDoubleNA, fuelP = N2kDoubleNA;
      int8_t load = 0, torque = 0;
      tN2kEngineDiscreteStatus1 status1;
      tN2kEngineDiscreteStatus2 status2;
      if (ParseN2kEngineParamDynamic(msg, inst, oilP, oilT, coolT, altV, fuelR,
                                    hours, coolP, fuelP, load, torque, status1, status2)) {
        if (!N2kIsNA(oilP)) { t.hasOilPressure = true; t.oilPressureKpa = static_cast<int>(std::lround(oilP / 1000.0)); }
        if (!N2kIsNA(coolT)) { t.hasEngineTemp = true; t.engineTempC = kelvinToC(coolT); }
        if (!N2kIsNA(altV)) { t.hasBatteryV = true; t.batteryV = altV; }
        if (!N2kIsNA(hours)) { t.hasEngineHours = true; t.engineHours = hours / 3600.0; }
        t.hasEngWarn = true;
        t.engWarn = status1.Status;
      }
      break;
    }
    case 127505UL: {  // Fluid Level (fuel & ballast)
      tN2kFluidType ftype;
      double level = N2kDoubleNA, cap = N2kDoubleNA;
      if (ParseN2kFluidLevel(msg, inst, ftype, level, cap) && !N2kIsNA(level)) {
        if (ftype == N2kft_Fuel) {
          t.hasFuel = true;
          t.fuelPct = level;
        } else if (ftype == N2kft_Water || ftype == N2kft_BlackWater) {
          const int rounded = static_cast<int>(std::lround(level));
          if (inst == 0) { t.hasBallastP = true; t.ballastP = rounded; }
          else if (inst == 1) { t.hasBallastS = true; t.ballastS = rounded; }
          else if (inst == 2) { t.hasBallastC = true; t.ballastC = rounded; }
        }
      }
      break;
    }
    case 127508UL: {  // Battery Status
      double v = N2kDoubleNA, i = N2kDoubleNA, temp = N2kDoubleNA;
      if (ParseN2kDCBatStatus(msg, inst, v, i, temp, sid) && inst == 0 && !N2kIsNA(v)) {
        if (!t.hasBatteryV) { t.hasBatteryV = true; t.batteryV = v; }
      }
      break;
    }
    case 130576UL: {  // Small Craft Status (Trim / Surf Tabs)
      int8_t port = 0, stbd = 0;
      if (ParseN2kTrimTab(msg, port, stbd)) {
        if (port != N2kInt8NA) { t.hasTabP = true; t.tabP = port; }
        if (stbd != N2kInt8NA) { t.hasTabS = true; t.tabS = stbd; }
      }
      break;
    }
    case 129026UL: {  // COG & SOG Rapid Update
      tN2kHeadingReference ref;
      double cog = N2kDoubleNA, sog = N2kDoubleNA;
      if (ParseN2kCOGSOGRapid(msg, sid, ref, cog, sog) && !N2kIsNA(sog)) {
        t.hasSog = true;
        t.sogMps = sog;
      }
      break;
    }
    default:
      break;
  }

  if (stats != nullptr && ctx.onSniffJson != nullptr && ctx.mode != SniffMode::Off) {
    if (ctx.mode == SniffMode::All || !stats->known) {
      char buf[220];
      const size_t n = TelemetryState::formatPgnSniffJson(*stats, buf, sizeof(buf));
      if (n > 0) {
        ctx.onSniffJson(buf, n);
      }
    }
  }
}

}  // namespace moomba
