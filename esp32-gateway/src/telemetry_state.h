#pragma once

#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstring>

#include "config.h"

namespace moomba {

struct BoatTelemetry {
  bool hasDepth = false;
  double depthM = 0.0;

  bool hasDepthOffset = false;
  double depthOffsetM = 0.0;

  bool hasStw = false;
  double stwMps = 0.0;

  bool hasSog = false;
  double sogMps = 0.0;

  bool hasWaterTemp = false;
  double waterTempC = 0.0;

  bool hasRoll = false;
  double rollDeg = 0.0;

  bool hasPitch = false;
  double pitchDeg = 0.0;

  bool hasRpm = false;
  int rpm = 0;

  bool hasEngineTemp = false;
  double engineTempC = 0.0;

  bool hasOilPressure = false;
  int oilPressureKpa = 0;

  bool hasBatteryV = false;
  double batteryV = 0.0;

  bool hasEngineHours = false;
  double engineHours = 0.0;

  bool hasFuel = false;
  double fuelPct = 0.0;

  bool hasBallastP = false;
  int ballastP = 0;

  bool hasBallastS = false;
  int ballastS = 0;

  bool hasBallastC = false;
  int ballastC = 0;

  bool hasTabP = false;
  int tabP = 0;

  bool hasTabS = false;
  int tabS = 0;

  bool hasEngWarn = false;
  uint16_t engWarn = 0;

  // Optional SAE J1939 fields (used when BUS_PROTOCOL_J1939=1)
  bool isJ1939 = false;

  bool hasFuelRate = false;
  double fuelRateLph = 0.0;

  bool hasEngineLoad = false;
  int engineLoadPct = 0;

  bool hasTorque = false;
  int torquePct = 0;

  bool hasThrottle = false;
  double throttlePct = 0.0;

  bool hasActiveDtc = false;
  uint32_t dtcSpn = 0;
  uint8_t dtcFmi = 0;
};

struct PgnStats {
  bool used = false;
  uint32_t pgn = 0;
  uint8_t src = 0;
  bool known = false;
  uint32_t count = 0;
  uint32_t windowStartMs = 0;
  uint32_t windowCount = 0;
  float hz = 0.0f;
  uint8_t dataLen = 0;
  uint8_t lastData[MAX_SNIFF_BYTES] = {};
  uint8_t diffMask[MAX_SNIFF_BYTES] = {};
};

class TelemetryState {
 public:
  BoatTelemetry telemetry;
  uint32_t frameWindowStartMs = 0;
  uint32_t frameWindowCount = 0;
  uint32_t fps = 0;

  void reset() {
    telemetry = BoatTelemetry{};
    for (size_t i = 0; i < MAX_TRACKED_PGNS; ++i) {
      pgns_[i] = PgnStats{};
    }
    uniquePgnCount_ = 0;
    frameWindowStartMs = 0;
    frameWindowCount = 0;
    fps = 0;
  }

  void recordFrame(uint32_t nowMs) {
    if (frameWindowStartMs == 0) {
      frameWindowStartMs = nowMs;
      frameWindowCount = 1;
      return;
    }
    ++frameWindowCount;
    const uint32_t elapsed = nowMs - frameWindowStartMs;
    if (elapsed >= 1000) {
      fps = (frameWindowCount * 1000U) / elapsed;
      frameWindowStartMs = nowMs;
      frameWindowCount = 0;
    }
  }

  PgnStats* recordPgn(uint32_t pgn, uint8_t src, bool known,
                      const uint8_t* data, size_t len, uint32_t nowMs) {
    recordFrame(nowMs);
    PgnStats* slot = findOrAlloc(pgn, src, known, nowMs);
    if (slot == nullptr) {
      return nullptr;
    }

    const size_t copyLen = len > MAX_SNIFF_BYTES ? MAX_SNIFF_BYTES : len;
    if (slot->count == 0) {
      std::memset(slot->diffMask, 0, sizeof(slot->diffMask));
    } else {
      for (size_t i = 0; i < copyLen; ++i) {
        const bool changed = (i >= slot->dataLen) || (slot->lastData[i] != data[i]);
        slot->diffMask[i] = changed ? 1 : 0;
      }
      for (size_t i = copyLen; i < MAX_SNIFF_BYTES; ++i) {
        slot->diffMask[i] = 0;
      }
    }
    if (copyLen > 0 && data != nullptr) {
      std::memcpy(slot->lastData, data, copyLen);
    }
    slot->dataLen = static_cast<uint8_t>(copyLen);
    slot->count++;

    slot->windowCount++;
    const uint32_t elapsed = nowMs - slot->windowStartMs;
    if (elapsed >= 1000) {
      slot->hz = (static_cast<float>(slot->windowCount) * 1000.0f) / static_cast<float>(elapsed);
      slot->windowStartMs = nowMs;
      slot->windowCount = 0;
    }
    return slot;
  }

  uint32_t uniquePgnCount() const { return uniquePgnCount_; }

  size_t formatTelemetryJson(char* out, size_t outSize, uint32_t uptimeMs) const {
    if (out == nullptr || outSize == 0) return 0;
    size_t pos = 0;
    append(out, outSize, pos, "{\"v\":1,\"ts\":%u", static_cast<unsigned>(uptimeMs));
    if (telemetry.isJ1939)        append(out, outSize, pos, ",\"bus\":\"%s\"", "j1939");
    if (telemetry.hasDepth)       append(out, outSize, pos, ",\"d\":%.2f", telemetry.depthM);
    if (telemetry.hasDepthOffset) append(out, outSize, pos, ",\"do\":%.2f", telemetry.depthOffsetM);
    if (telemetry.hasStw)         append(out, outSize, pos, ",\"stw\":%.2f", telemetry.stwMps);
    if (telemetry.hasSog)         append(out, outSize, pos, ",\"sog\":%.2f", telemetry.sogMps);
    if (telemetry.hasWaterTemp)   append(out, outSize, pos, ",\"wt\":%.1f", telemetry.waterTempC);
    if (telemetry.hasRoll)        append(out, outSize, pos, ",\"rol\":%.1f", telemetry.rollDeg);
    if (telemetry.hasPitch)       append(out, outSize, pos, ",\"pit\":%.1f", telemetry.pitchDeg);
    if (telemetry.hasRpm)         append(out, outSize, pos, ",\"rpm\":%d", telemetry.rpm);
    if (telemetry.hasEngineTemp)  append(out, outSize, pos, ",\"et\":%.1f", telemetry.engineTempC);
    if (telemetry.hasOilPressure) append(out, outSize, pos, ",\"op\":%d", telemetry.oilPressureKpa);
    if (telemetry.hasBatteryV)    append(out, outSize, pos, ",\"bv\":%.2f", telemetry.batteryV);
    if (telemetry.hasEngineHours) append(out, outSize, pos, ",\"eh\":%.1f", telemetry.engineHours);
    if (telemetry.hasFuel)        append(out, outSize, pos, ",\"fl\":%.1f", telemetry.fuelPct);
    if (telemetry.hasBallastP)    append(out, outSize, pos, ",\"bp\":%d", telemetry.ballastP);
    if (telemetry.hasBallastS)    append(out, outSize, pos, ",\"bs\":%d", telemetry.ballastS);
    if (telemetry.hasBallastC)    append(out, outSize, pos, ",\"bc\":%d", telemetry.ballastC);
    if (telemetry.hasTabP)        append(out, outSize, pos, ",\"tp\":%d", telemetry.tabP);
    if (telemetry.hasTabS)        append(out, outSize, pos, ",\"tsb\":%d", telemetry.tabS);
    if (telemetry.hasFuelRate)    append(out, outSize, pos, ",\"fr\":%.1f", telemetry.fuelRateLph);
    if (telemetry.hasEngineLoad)  append(out, outSize, pos, ",\"eld\":%d", telemetry.engineLoadPct);
    if (telemetry.hasTorque)      append(out, outSize, pos, ",\"trq\":%d", telemetry.torquePct);
    if (telemetry.hasThrottle)    append(out, outSize, pos, ",\"thr\":%.1f", telemetry.throttlePct);
    if (telemetry.hasActiveDtc) {
      append(out, outSize, pos, ",\"spn\":%u,\"fmi\":%u",
             static_cast<unsigned>(telemetry.dtcSpn),
             static_cast<unsigned>(telemetry.dtcFmi));
    }
    if (telemetry.hasEngWarn)     append(out, outSize, pos, ",\"engw\":%u", static_cast<unsigned>(telemetry.engWarn));
    append(out, outSize, pos, ",\"pgns\":%u,\"fps\":%u}",
           static_cast<unsigned>(uniquePgnCount_),
           static_cast<unsigned>(fps));
    return pos;
  }

  static size_t formatPgnSniffJson(const PgnStats& entry, char* out, size_t outSize) {
    if (out == nullptr || outSize == 0) return 0;
    char hexBuf[MAX_SNIFF_BYTES * 2 + 1];
    char diffBuf[MAX_SNIFF_BYTES * 2 + 1];
    for (size_t i = 0; i < entry.dataLen; ++i) {
      std::snprintf(hexBuf + i * 2, 3, "%02x", entry.lastData[i]);
      std::snprintf(diffBuf + i * 2, 3, "%02x", entry.diffMask[i]);
    }
    hexBuf[entry.dataLen * 2] = '\0';
    diffBuf[entry.dataLen * 2] = '\0';

    const int n = std::snprintf(
        out, outSize,
        "{\"pgn\":%u,\"src\":%u,\"known\":%s,\"hz\":%.1f,\"hex\":\"%s\",\"diff\":\"%s\"}",
        static_cast<unsigned>(entry.pgn),
        static_cast<unsigned>(entry.src),
        entry.known ? "true" : "false",
        entry.hz,
        hexBuf,
        diffBuf);
    if (n <= 0) return 0;
    return static_cast<size_t>(n) >= outSize ? outSize - 1 : static_cast<size_t>(n);
  }

 private:
  PgnStats pgns_[MAX_TRACKED_PGNS] = {};
  uint32_t uniquePgnCount_ = 0;

  PgnStats* findOrAlloc(uint32_t pgn, uint8_t src, bool known, uint32_t nowMs) {
    bool pgnAlreadySeen = false;
    PgnStats* empty = nullptr;
    for (size_t i = 0; i < MAX_TRACKED_PGNS; ++i) {
      if (pgns_[i].used) {
        if (pgns_[i].pgn == pgn) {
          pgnAlreadySeen = true;
          if (pgns_[i].src == src) {
            return &pgns_[i];
          }
        }
      } else if (empty == nullptr) {
        empty = &pgns_[i];
      }
    }
    if (empty != nullptr) {
      empty->used = true;
      empty->pgn = pgn;
      empty->src = src;
      empty->known = known;
      empty->windowStartMs = nowMs;
      if (!pgnAlreadySeen) {
        uniquePgnCount_++;
      }
      return empty;
    }
    return nullptr;
  }

  template <typename... Args>
  static void append(char* out, size_t outSize, size_t& pos, const char* fmt, Args... args) {
    if (pos >= outSize) return;
    const int n = std::snprintf(out + pos, outSize - pos, fmt, args...);
    if (n > 0) {
      pos += static_cast<size_t>(n);
      if (pos >= outSize) pos = outSize - 1;
    }
  }
};

}  // namespace moomba
