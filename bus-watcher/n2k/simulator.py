"""Realistic 2019 Moomba Craz NMEA 2000 CAN bus frame simulator."""

from __future__ import annotations

import math
import time

from .protocol import (
    CanFrame,
    build_can_id,
    encode_attitude,
    encode_battery_status,
    encode_boat_speed,
    encode_cog_sog,
    encode_engine_dynamic,
    encode_engine_rapid,
    encode_env_legacy,
    encode_fast_packet,
    encode_fluid_level,
    encode_position,
    encode_trim_tabs,
    encode_water_depth,
)

# Simulated NMEA 2000 source addresses
SRC_DST810 = 15
SRC_INDMAR_ECU = 0
SRC_MOOMBA_GATEWAY = 42
SRC_GPS = 20

MPS_PER_MPH = 0.44704


class MoombaCrazSimulator:
    """Generates realistic 29-bit CAN frames for a 2019 Moomba Craz."""

    def __init__(self, scenario: str = "cycle", start_time: float | None = None) -> None:
        if scenario not in ("cycle", "surf", "cruise", "shallow"):
            raise ValueError(f"Unknown scenario: {scenario}")
        self.scenario = scenario
        self._start = time.monotonic() if start_time is None else start_time
        self._seq_127489 = 0
        self._sid = 0
        self._tick = 0

    def _state_at(self, elapsed: float) -> dict[str, float | int]:
        wobble = math.sin(elapsed * 0.7)
        wobble2 = math.cos(elapsed * 0.4)

        mode = self.scenario
        if mode == "cycle":
            # Cycle every 40 seconds: dock (8s) -> cruise (10s) -> surf (12s) -> shallow (10s)
            phase = elapsed % 40.0
            if phase < 8.0:
                mode = "dock"
            elif phase < 18.0:
                mode = "cruise"
            elif phase < 30.0:
                mode = "surf"
            else:
                mode = "shallow"

        if mode == "dock":
            return {
                "depth_m": 2.4 + 0.1 * wobble,
                "stw_mph": 0.2 + 0.1 * abs(wobble),
                "water_temp_c": 23.1,
                "roll_deg": 0.4 * wobble,
                "pitch_deg": 0.6 + 0.2 * wobble2,
                "rpm": int(720 + 25 * wobble),
                "coolant_c": 71.0 + 0.5 * wobble2,
                "oil_kpa": 240.0 + 10.0 * wobble,
                "voltage_v": 13.7 + 0.05 * wobble,
                "fuel_rate_lph": 3.2,
                "fuel_pct": 81.5,
                "ballast_p": 0,
                "ballast_s": 0,
                "ballast_c": 0,
                "tab_p": 0,
                "tab_s": 0,
                "status1": 0,
                "autowake_state": 0x01,
            }

        if mode == "cruise":
            return {
                "depth_m": 9.8 + 0.6 * wobble,
                "stw_mph": 24.0 + 0.7 * wobble,
                "water_temp_c": 23.4,
                "roll_deg": 0.8 * wobble,
                "pitch_deg": 3.8 + 0.4 * wobble2,
                "rpm": int(3820 + 90 * wobble),
                "coolant_c": 76.5 + 0.8 * wobble2,
                "oil_kpa": 390.0 + 12.0 * wobble,
                "voltage_v": 14.0 + 0.05 * wobble,
                "fuel_rate_lph": 36.5,
                "fuel_pct": 79.0,
                "ballast_p": 0,
                "ballast_s": 0,
                "ballast_c": 0,
                "tab_p": 25,
                "tab_s": 25,
                "status1": 0,
                "autowake_state": 0x02,
            }

        if mode == "shallow":
            # Smoothly drop depth from ~3.6 m (11.8 ft) down to ~0.98 m (3.2 ft)
            sub = (elapsed % 10.0) / 10.0
            depth_m = max(0.95, 3.6 - 2.65 * sub + 0.06 * wobble)
            return {
                "depth_m": depth_m,
                "stw_mph": 6.4 + 0.3 * wobble,
                "water_temp_c": 24.2,
                "roll_deg": 0.6 * wobble,
                "pitch_deg": 1.8 + 0.2 * wobble2,
                "rpm": int(1450 + 40 * wobble),
                "coolant_c": 74.2,
                "oil_kpa": 295.0,
                "voltage_v": 13.85,
                "fuel_rate_lph": 9.8,
                "fuel_pct": 77.2,
                "ballast_p": 100,
                "ballast_s": 85,
                "ballast_c": 100,
                "tab_p": 0,
                "tab_s": 0,
                "status1": 0,
                "autowake_state": 0x04,
            }

        # Default: surf starboard
        return {
            "depth_m": 5.6 + 0.35 * wobble,
            "stw_mph": 11.2 + 0.2 * wobble,
            "water_temp_c": 23.4 + 0.1 * wobble2,
            "roll_deg": 6.5 + 0.4 * wobble,
            "pitch_deg": 6.0 + 0.3 * wobble2,
            "rpm": int(3250 + 55 * wobble),
            "coolant_c": 75.5 + 0.6 * wobble2,
            "oil_kpa": 358.0 + 8.0 * wobble,
            "voltage_v": 13.9 + 0.04 * wobble,
            "fuel_rate_lph": 28.4,
            "fuel_pct": 78.0,
            "ballast_p": 100,
            "ballast_s": 85,
            "ballast_c": 100,
            "tab_p": 0,
            "tab_s": 75,
            "status1": 0,
            "autowake_state": 0x08,
        }

    def next_burst(self, timestamp: float | None = None) -> list[CanFrame]:
        """Emit one 200 ms (5 Hz) burst of realistic NMEA 2000 frames."""
        ts = time.monotonic() if timestamp is None else timestamp
        elapsed = max(0.0, ts - self._start)
        s = self._state_at(elapsed)
        frames: list[CanFrame] = []
        self._sid = (self._sid + 1) & 0xFF
        self._tick += 1

        stw_mps = float(s["stw_mph"]) * MPS_PER_MPH
        sog_mps = stw_mps + 0.08 * math.sin(elapsed * 0.3)

        # DST810 speed @ 5 Hz
        frames.append(CanFrame(
            timestamp=ts,
            can_id=build_can_id(2, 128259, SRC_DST810),
            data=encode_boat_speed(stw_mps, sog_mps=sog_mps, sid=self._sid),
        ))
        # DST810 attitude @ 5 Hz
        frames.append(CanFrame(
            timestamp=ts,
            can_id=build_can_id(3, 127257, SRC_DST810),
            data=encode_attitude(142.0 + math.sin(elapsed * 0.1) * 3.0, float(s["pitch_deg"]), float(s["roll_deg"]), sid=self._sid),
        ))
        # Indmar Raptor rapid update @ 5 Hz
        frames.append(CanFrame(
            timestamp=ts,
            can_id=build_can_id(2, 127488, SRC_INDMAR_ECU),
            data=encode_engine_rapid(float(s["rpm"]), boost_kpa=0.0, tilt_trim_pct=0, instance=0),
        ))

        # 1 Hz group (every 5th burst)
        if self._tick % 5 == 1:
            frames.append(CanFrame(
                timestamp=ts,
                can_id=build_can_id(3, 128267, SRC_DST810),
                data=encode_water_depth(float(s["depth_m"]), offset_m=0.30, range_m=100.0, sid=self._sid),
            ))
            frames.append(CanFrame(
                timestamp=ts,
                can_id=build_can_id(5, 130310, SRC_DST810),
                data=encode_env_legacy(float(s["water_temp_c"]), air_temp_c=27.5, sid=self._sid),
            ))
            # Indmar dynamic parameters (26-byte Fast-Packet)
            dyn_payload = encode_engine_dynamic(
                oil_pressure_kpa=float(s["oil_kpa"]),
                oil_temp_c=float(s["coolant_c"]) + 11.0,
                coolant_temp_c=float(s["coolant_c"]),
                alternator_v=float(s["voltage_v"]),
                fuel_rate_lph=float(s["fuel_rate_lph"]),
                engine_hours=245.3 + elapsed / 3600.0,
                status1=int(s["status1"]),
                status2=0,
                instance=0,
            )
            self._seq_127489 = (self._seq_127489 + 1) & 0x07
            dyn_cid = build_can_id(2, 127489, SRC_INDMAR_ECU)
            for chunk in encode_fast_packet(self._seq_127489, dyn_payload):
                frames.append(CanFrame(timestamp=ts, can_id=dyn_cid, data=chunk))

            # Fluid levels: fuel (type 0) + ballast P/S/C (type 5 instances 0/1/2)
            frames.append(CanFrame(
                timestamp=ts,
                can_id=build_can_id(6, 127505, SRC_MOOMBA_GATEWAY),
                data=encode_fluid_level(0, 0, float(s["fuel_pct"]), 185.0),
            ))
            frames.append(CanFrame(
                timestamp=ts,
                can_id=build_can_id(6, 127505, SRC_MOOMBA_GATEWAY),
                data=encode_fluid_level(0, 5, float(s["ballast_p"]), 400.0),
            ))
            frames.append(CanFrame(
                timestamp=ts,
                can_id=build_can_id(6, 127505, SRC_MOOMBA_GATEWAY),
                data=encode_fluid_level(1, 5, float(s["ballast_s"]), 400.0),
            ))
            frames.append(CanFrame(
                timestamp=ts,
                can_id=build_can_id(6, 127505, SRC_MOOMBA_GATEWAY),
                data=encode_fluid_level(2, 5, float(s["ballast_c"]), 400.0),
            ))
            # Trim tabs / surf plates
            frames.append(CanFrame(
                timestamp=ts,
                can_id=build_can_id(3, 130576, SRC_MOOMBA_GATEWAY),
                data=encode_trim_tabs(int(s["tab_p"]), int(s["tab_s"])),
            ))
            # Battery status
            frames.append(CanFrame(
                timestamp=ts,
                can_id=build_can_id(6, 127508, SRC_INDMAR_ECU),
                data=encode_battery_status(float(s["voltage_v"]), current_a=12.4, temp_c=28.0, instance=0, sid=self._sid),
            ))
            # GPS rapid updates
            frames.append(CanFrame(
                timestamp=ts,
                can_id=build_can_id(2, 129026, SRC_GPS),
                data=encode_cog_sog(142.0, sog_mps, sid=self._sid),
            ))
            frames.append(CanFrame(
                timestamp=ts,
                can_id=build_can_id(2, 129025, SRC_GPS),
                data=encode_position(39.096848 + elapsed * 1e-5, -120.032351 + elapsed * 1e-5),
            ))

            # Simulated proprietary / unknown Moomba AutoWake & Flow PGNs for sniffer testing
            # Manufacturer ID 0x999 (fake/example) encoded in first 2 bytes LE + industry code 4
            frames.append(CanFrame(
                timestamp=ts,
                can_id=build_can_id(6, 130816, SRC_MOOMBA_GATEWAY),
                data=bytes([
                    0x9F, 0x99,
                    int(s["autowake_state"]),
                    int(s["tab_p"]),
                    int(s["tab_s"]),
                    int(elapsed * 2) & 0xFF,
                    0x00,
                    0xA5,
                ]),
            ))
            frames.append(CanFrame(
                timestamp=ts,
                can_id=build_can_id(6, 65280, SRC_MOOMBA_GATEWAY),
                data=bytes([
                    0x9F, 0x99,
                    0x10,
                    int(s["ballast_p"]),
                    int(s["ballast_s"]),
                    int(s["ballast_c"]),
                    self._tick & 0xFF,
                    0x55,
                ]),
            ))

        return frames
