#pragma once

#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>

#include "telemetry_state.h"

namespace moomba {

enum class J1939SniffMode { Off, All, UnknownOnly };

struct J1939Context {
  TelemetryState* state = nullptr;
  J1939SniffMode mode = J1939SniffMode::UnknownOnly;
  void (*onSniffJson)(const char* json, size_t len) = nullptr;

  // Lightweight single-slot BAM reassembler (handles multi-fault DM1/DM2)
  bool bamActive = false;
  uint8_t bamSrc = 0;
  uint32_t bamTargetPgn = 0;
  uint16_t bamTotalBytes = 0;
  uint8_t bamTotalPackets = 0;
  uint8_t bamNextSeq = 1;
  uint16_t bamWritten = 0;
  uint32_t bamStartMs = 0;
  uint8_t bamBuf[128] = {};
};

inline void parseCanIdJ1939(uint32_t canId, uint32_t& pgn, uint8_t& src) {
  const uint32_t cid = canId & 0x1FFFFFFFUL;
  src = static_cast<uint8_t>(cid & 0xFFU);
  const uint8_t ps = static_cast<uint8_t>((cid >> 8) & 0xFFU);
  const uint8_t pf = static_cast<uint8_t>((cid >> 16) & 0xFFU);
  const uint32_t dp = (cid >> 24) & 0x01UL;
  const uint32_t edp = (cid >> 25) & 0x01UL;
  if (pf < 240U) {
    pgn = (edp << 17) | (dp << 16) | (static_cast<uint32_t>(pf) << 8);
  } else {
    pgn = (edp << 17) | (dp << 16) | (static_cast<uint32_t>(pf) << 8) | ps;
  }
}

inline bool isKnownJ1939Pgn(uint32_t pgn) {
  switch (pgn) {
    case 59392UL:
    case 59904UL:
    case 60160UL:
    case 60416UL:
    case 60928UL:
    case 61184UL:
    case 61443UL:
    case 61444UL:
    case 65226UL:
    case 65227UL:
    case 65253UL:
    case 65257UL:
    case 65262UL:
    case 65263UL:
    case 65265UL:
    case 65266UL:
    case 65270UL:
    case 65271UL:
      return true;
    default:
      return false;
  }
}

inline uint16_t readU16Le(const uint8_t* d) {
  return static_cast<uint16_t>(d[0]) | (static_cast<uint16_t>(d[1]) << 8);
}

inline uint32_t readU32Le(const uint8_t* d) {
  return static_cast<uint32_t>(d[0]) |
         (static_cast<uint32_t>(d[1]) << 8) |
         (static_cast<uint32_t>(d[2]) << 16) |
         (static_cast<uint32_t>(d[3]) << 24);
}

inline void decodeJ1939Payload(uint32_t pgn, uint8_t src, const uint8_t* data, size_t len,
                               J1939Context& ctx, uint32_t nowMs) {
  if (ctx.state == nullptr) return;
  BoatTelemetry& t = ctx.state->telemetry;
  t.isJ1939 = true;
  const bool known = isKnownJ1939Pgn(pgn);
  PgnStats* stats = ctx.state->recordPgn(pgn, src, known, data, len, nowMs);

  switch (pgn) {
    case 61444UL: {  // EEC1: torque (b2), RPM (b3..b4, 0.125 rpm/bit)
      if (len >= 5) {
        if (data[2] < 0xFE) {
          t.hasTorque = true;
          t.torquePct = static_cast<int>(data[2]) - 125;
        }
        const uint16_t rawRpm = readU16Le(data + 3);
        if (rawRpm < 0xFE00U) {
          t.hasRpm = true;
          t.rpm = static_cast<int>(std::lround(rawRpm * 0.125));
        }
      }
      break;
    }
    case 61443UL: {  // EEC2: throttle (b1, 0.4%/bit), load (b2, 1%/bit)
      if (len >= 3) {
        if (data[1] < 0xFE) {
          t.hasThrottle = true;
          t.throttlePct = data[1] * 0.4;
        }
        if (data[2] < 0xFE) {
          t.hasEngineLoad = true;
          t.engineLoadPct = static_cast<int>(data[2]);
        }
      }
      break;
    }
    case 65262UL: {  // ET1: coolant temp (b0, -40 C)
      if (len >= 1 && data[0] < 0xFE) {
        t.hasEngineTemp = true;
        t.engineTempC = static_cast<double>(data[0]) - 40.0;
      }
      break;
    }
    case 65263UL: {  // EFL/P1: oil pressure (b3, 4 kPa/bit)
      if (len >= 4 && data[3] < 0xFE) {
        t.hasOilPressure = true;
        t.oilPressureKpa = static_cast<int>(data[3]) * 4;
      }
      break;
    }
    case 65266UL: {  // LFE1: fuel rate (b0..b1, 0.05 L/h/bit)
      if (len >= 2) {
        const uint16_t raw = readU16Le(data);
        if (raw < 0xFE00U) {
          t.hasFuelRate = true;
          t.fuelRateLph = raw * 0.05;
        }
      }
      break;
    }
    case 65271UL: {  // VEP1: battery voltage (b4..b5, 0.05 V/bit)
      if (len >= 6) {
        const uint16_t raw = readU16Le(data + 4);
        if (raw < 0xFE00U) {
          t.hasBatteryV = true;
          t.batteryV = raw * 0.05;
        }
      }
      break;
    }
    case 65253UL: {  // HOURS: total engine hours (b0..b3, 0.05 h/bit)
      if (len >= 4) {
        const uint32_t raw = readU32Le(data);
        if (raw < 0xFE000000UL) {
          t.hasEngineHours = true;
          t.engineHours = raw * 0.05;
        }
      }
      break;
    }
    case 65265UL: {  // CCVS1: wheel/boat speed (b1..b2, 1/256 km/h)
      if (len >= 3) {
        const uint16_t raw = readU16Le(data + 1);
        if (raw < 0xFE00U) {
          t.hasSog = true;
          t.sogMps = (raw / 256.0) / 3.6;
        }
      }
      break;
    }
    case 65226UL: {  // DM1: active diagnostic trouble codes
      if (len >= 6) {
        t.hasEngWarn = true;
        t.engWarn = data[0];
        const uint8_t b0 = data[2];
        const uint8_t b1 = data[3];
        const uint8_t b2 = data[4];
        const uint8_t b3 = data[5];
        const bool empty = (b0 == 0 && b1 == 0 && b2 == 0 && b3 == 0) ||
                           (b0 == 0xFF && b1 == 0xFF && b2 == 0xFF && b3 == 0xFF);
        if (empty) {
          t.hasActiveDtc = false;
          t.dtcSpn = 0;
          t.dtcFmi = 0;
        } else {
          t.hasActiveDtc = true;
          t.dtcSpn = static_cast<uint32_t>(b0) |
                     (static_cast<uint32_t>(b1) << 8) |
                     ((static_cast<uint32_t>(b2) & 0xE0UL) << 11);
          t.dtcFmi = static_cast<uint8_t>(b2 & 0x1FU);
        }
      }
      break;
    }
    default:
      break;
  }

  if (stats != nullptr && ctx.onSniffJson != nullptr && ctx.mode != J1939SniffMode::Off) {
    if (ctx.mode == J1939SniffMode::All || !stats->known) {
      char buf[220];
      const size_t n = TelemetryState::formatPgnSniffJson(*stats, buf, sizeof(buf));
      if (n > 0) {
        ctx.onSniffJson(buf, n);
      }
    }
  }
}

inline void handleJ1939Frame(uint32_t canId, const uint8_t* data, size_t len,
                             J1939Context& ctx, uint32_t nowMs) {
  if (ctx.state == nullptr || data == nullptr) return;
  uint32_t pgn = 0;
  uint8_t src = 0;
  parseCanIdJ1939(canId, pgn, src);

  // Expire stale BAM session
  if (ctx.bamActive && (nowMs - ctx.bamStartMs > 2000U)) {
    ctx.bamActive = false;
  }

  if (pgn == 60416UL && len >= 8) {  // TP.CM
    ctx.state->recordPgn(pgn, src, true, data, len, nowMs);
    if (data[0] == 0x20U) {  // BAM
      const uint16_t total = static_cast<uint16_t>(data[1]) | (static_cast<uint16_t>(data[2]) << 8);
      if (total > 0 && total <= sizeof(ctx.bamBuf) && data[3] > 0) {
        ctx.bamActive = true;
        ctx.bamSrc = src;
        ctx.bamTargetPgn = static_cast<uint32_t>(data[5]) |
                           (static_cast<uint32_t>(data[6]) << 8) |
                           (static_cast<uint32_t>(data[7]) << 16);
        ctx.bamTotalBytes = total;
        ctx.bamTotalPackets = data[3];
        ctx.bamNextSeq = 1;
        ctx.bamWritten = 0;
        ctx.bamStartMs = nowMs;
      }
    }
    return;
  }

  if (pgn == 60160UL && len >= 2) {  // TP.DT
    ctx.state->recordPgn(pgn, src, true, data, len, nowMs);
    if (!ctx.bamActive || src != ctx.bamSrc || data[0] != ctx.bamNextSeq) {
      if (src == ctx.bamSrc) ctx.bamActive = false;
      return;
    }
    const size_t avail = len > 8 ? 7 : (len - 1);
    const size_t room = sizeof(ctx.bamBuf) - ctx.bamWritten;
    const size_t copyLen = avail < room ? avail : room;
    std::memcpy(ctx.bamBuf + ctx.bamWritten, data + 1, copyLen);
    ctx.bamWritten += static_cast<uint16_t>(copyLen);
    ctx.bamNextSeq++;
    if (ctx.bamNextSeq > ctx.bamTotalPackets || ctx.bamWritten >= ctx.bamTotalBytes) {
      const uint32_t targetPgn = ctx.bamTargetPgn;
      const uint16_t finalLen = ctx.bamTotalBytes < ctx.bamWritten ? ctx.bamTotalBytes : ctx.bamWritten;
      ctx.bamActive = false;
      decodeJ1939Payload(targetPgn, src, ctx.bamBuf, finalLen, ctx, nowMs);
    }
    return;
  }

  decodeJ1939Payload(pgn, src, data, len, ctx, nowMs);
}

}  // namespace moomba
