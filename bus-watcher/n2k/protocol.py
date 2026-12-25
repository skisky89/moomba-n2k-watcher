"""NMEA 2000 29-bit CAN ID parsing, Fast-Packet framing, and PGN encode/decode."""

from __future__ import annotations

from dataclasses import dataclass
import math
import struct
from typing import Any

# NMEA 2000 sentinel values (all 1s = unavailable / NA)
NA_U8 = 0xFF
NA_U16 = 0xFFFF
NA_S16 = 0x7FFF
NA_U32 = 0xFFFFFFFF
NA_S32 = 0x7FFFFFFF

# Registry of known PGNs: pgn -> (name, is_fast_packet)
KNOWN_PGNS: dict[int, tuple[str, bool]] = {
    59392: ("ISO Acknowledgement", False),
    59904: ("ISO Request", False),
    60928: ("ISO Address Claim", False),
    126996: ("Product Information", True),
    127257: ("Attitude", False),
    127488: ("Engine Parameters, Rapid Update", False),
    127489: ("Engine Parameters, Dynamic", True),
    127505: ("Fluid Level", False),
    127508: ("Battery Status", False),
    128259: ("Speed, Water Referenced", False),
    128267: ("Water Depth", False),
    129025: ("Position, Rapid Update", False),
    129026: ("COG & SOG, Rapid Update", False),
    129029: ("GNSS Position Data", True),
    130310: ("Environmental Parameters (Legacy)", False),
    130311: ("Environmental Parameters", False),
    130316: ("Temperature, Extended Range", False),
    130576: ("Small Craft Status (Trim Tabs)", False),
}

FAST_PACKET_PGNS = {pgn for pgn, (_, is_fp) in KNOWN_PGNS.items() if is_fp}

FLUID_TYPES = {
    0: "fuel",
    1: "fresh_water",
    2: "waste_water",
    3: "live_well",
    4: "oil",
    5: "black_water",
}


@dataclass(frozen=True)
class CanFrame:
    """Single 29-bit CAN frame (extended ID)."""

    timestamp: float
    can_id: int
    data: bytes


@dataclass(frozen=True)
class ParsedCanId:
    """Decoded 29-bit ISO 11783 / NMEA 2000 CAN identifier."""

    priority: int
    pgn: int
    src: int
    dst: int


def parse_can_id(can_id: int) -> ParsedCanId:
    """Parse a 29-bit extended CAN ID into priority, PGN, source, and destination."""
    cid = can_id & 0x1FFFFFFF
    src = cid & 0xFF
    ps = (cid >> 8) & 0xFF
    pf = (cid >> 16) & 0xFF
    dp = (cid >> 24) & 0x01
    edp = (cid >> 25) & 0x01
    priority = (cid >> 26) & 0x07

    if pf < 240:
        # PDU1: peer-to-peer (PS is destination address)
        pgn = (edp << 17) | (dp << 16) | (pf << 8)
        dst = ps
    else:
        # PDU2: broadcast (PS is group extension)
        pgn = (edp << 17) | (dp << 16) | (pf << 8) | ps
        dst = 0xFF
    return ParsedCanId(priority=priority, pgn=pgn, src=src, dst=dst)


def build_can_id(priority: int, pgn: int, src: int, dst: int = 0xFF) -> int:
    """Build a 29-bit extended CAN ID from priority, PGN, source, and destination."""
    edp = (pgn >> 17) & 0x01
    dp = (pgn >> 16) & 0x01
    pf = (pgn >> 8) & 0xFF
    ps = (dst & 0xFF) if pf < 240 else (pgn & 0xFF)
    return (
        ((priority & 0x07) << 26)
        | (edp << 25)
        | (dp << 24)
        | (pf << 16)
        | (ps << 8)
        | (src & 0xFF)
    )


def encode_fast_packet(seq: int, payload: bytes) -> list[bytes]:
    """Fragment a >8-byte NMEA 2000 payload into Fast-Packet CAN frames (8 bytes each)."""
    total_len = len(payload)
    if total_len > 223:
        raise ValueError(f"Fast-Packet payload too large: {total_len} > 223 bytes")
    seq_bits = (seq & 0x07) << 5
    frames: list[bytes] = []

    # Frame 0: [seq|0, total_len, 6 data bytes]
    chunk0 = payload[:6].ljust(6, b"\xff")
    frames.append(bytes([seq_bits | 0, total_len]) + chunk0)

    # Subsequent frames: [seq|idx, 7 data bytes]
    offset = 6
    frame_idx = 1
    while offset < total_len:
        chunk = payload[offset : offset + 7].ljust(7, b"\xff")
        frames.append(bytes([seq_bits | (frame_idx & 0x1F)]) + chunk)
        offset += 7
        frame_idx += 1
    return frames


class _FastPacketBuffer:
    __slots__ = ("seq", "total_len", "next_frame", "buf", "started_at")

    def __init__(self, seq: int, total_len: int, initial: bytes, ts: float) -> None:
        self.seq = seq
        self.total_len = total_len
        self.next_frame = 1
        self.buf = bytearray(initial)
        self.started_at = ts


class FastPacketReassembler:
    """Reassembles interleaved NMEA 2000 Fast-Packet messages keyed by (src, pgn)."""

    def __init__(self, stale_timeout_s: float = 1.5) -> None:
        self._stale_timeout_s = stale_timeout_s
        self._buffers: dict[tuple[int, int], _FastPacketBuffer] = {}

    def feed(self, src: int, pgn: int, data: bytes, timestamp: float) -> bytes | None:
        """Process one 8-byte Fast-Packet CAN frame. Returns full payload when complete."""
        if len(data) < 2:
            return None

        self._evict_stale(timestamp)
        key = (src, pgn)
        header = data[0]
        seq = (header >> 5) & 0x07
        frame_idx = header & 0x1F

        if frame_idx == 0:
            total_len = data[1]
            if total_len == 0 or total_len > 223:
                self._buffers.pop(key, None)
                return None
            initial = data[2:]
            if len(initial) >= total_len:
                self._buffers.pop(key, None)
                return bytes(initial[:total_len])
            self._buffers[key] = _FastPacketBuffer(seq, total_len, initial, timestamp)
            return None

        state = self._buffers.get(key)
        if state is None or state.seq != seq or frame_idx != state.next_frame:
            # Out of order or missing start frame — drop cleanly
            self._buffers.pop(key, None)
            return None

        state.buf.extend(data[1:])
        state.next_frame += 1
        if len(state.buf) >= state.total_len:
            payload = bytes(state.buf[: state.total_len])
            del self._buffers[key]
            return payload
        return None

    def _evict_stale(self, now: float) -> None:
        stale = [k for k, v in self._buffers.items() if now - v.started_at > self._stale_timeout_s]
        for k in stale:
            del self._buffers[k]


def _opt_u8(data: bytes, offset: int) -> int | None:
    if len(data) <= offset:
        return None
    val = data[offset]
    return None if val == NA_U8 else val


def _opt_u16(data: bytes, offset: int) -> int | None:
    if len(data) < offset + 2:
        return None
    val = struct.unpack_from("<H", data, offset)[0]
    return None if val == NA_U16 else val


def _opt_s16(data: bytes, offset: int) -> int | None:
    if len(data) < offset + 2:
        return None
    val = struct.unpack_from("<h", data, offset)[0]
    return None if val == NA_S16 else val


def _opt_u32(data: bytes, offset: int) -> int | None:
    if len(data) < offset + 4:
        return None
    val = struct.unpack_from("<I", data, offset)[0]
    return None if val == NA_U32 else val


def _opt_s32(data: bytes, offset: int) -> int | None:
    if len(data) < offset + 4:
        return None
    val = struct.unpack_from("<i", data, offset)[0]
    return None if val == NA_S32 else val


def decode_pgn(pgn: int, data: bytes) -> dict[str, Any] | None:
    """Decode supported NMEA 2000 PGNs into a dict of SI values. Returns None if unknown."""
    if pgn == 128267:
        # Water Depth: sid(u8), depth(u32, 0.01m), offset(s16, 0.001m), range(u8, 10m)
        depth_raw = _opt_u32(data, 1)
        offset_raw = _opt_s16(data, 5)
        range_raw = _opt_u8(data, 7)
        return {
            "sid": data[0] if data else None,
            "depth_m": None if depth_raw is None else round(depth_raw * 0.01, 2),
            "offset_m": None if offset_raw is None else round(offset_raw * 0.001, 3),
            "range_m": None if range_raw is None else range_raw * 10.0,
        }

    if pgn == 128259:
        # Speed, Water Referenced: sid(u8), stw(u16, 0.01 m/s), sog(u16, 0.01 m/s), type(u8)
        stw_raw = _opt_u16(data, 1)
        sog_raw = _opt_u16(data, 3)
        sensor_type = _opt_u8(data, 5)
        return {
            "sid": data[0] if data else None,
            "stw_mps": None if stw_raw is None else round(stw_raw * 0.01, 2),
            "sog_mps": None if sog_raw is None else round(sog_raw * 0.01, 2),
            "sensor_type": sensor_type,
        }

    if pgn == 130310:
        # Environmental Parameters (Legacy): sid(u8), water_temp(u16, 0.01 K), air_temp(u16, 0.01 K), pressure(u16, 100 Pa)
        wt_raw = _opt_u16(data, 1)
        at_raw = _opt_u16(data, 3)
        return {
            "sid": data[0] if data else None,
            "water_temp_c": None if wt_raw is None else round(wt_raw * 0.01 - 273.15, 2),
            "air_temp_c": None if at_raw is None else round(at_raw * 0.01 - 273.15, 2),
        }

    if pgn == 130311:
        # Environmental Parameters: sid(u8), temp_src(6 bits) | humid_src(2 bits), temp(u16, 0.01 K)
        if len(data) < 4:
            return None
        temp_src = data[1] & 0x3F
        temp_raw = _opt_u16(data, 2)
        temp_c = None if temp_raw is None else round(temp_raw * 0.01 - 273.15, 2)
        result: dict[str, Any] = {"sid": data[0], "temp_source": temp_src}
        if temp_src == 0:
            result["water_temp_c"] = temp_c
        else:
            result["temp_c"] = temp_c
        return result

    if pgn == 130316:
        # Temperature, Extended Range: sid(u8), inst(u8), source(u8), temp(u24, 0.001 K)
        if len(data) < 6:
            return None
        temp_source = data[2]
        raw24 = data[3] | (data[4] << 8) | (data[5] << 16)
        temp_c = None if raw24 == 0xFFFFFF else round(raw24 * 0.001 - 273.15, 2)
        out: dict[str, Any] = {"sid": data[0], "instance": data[1], "temp_source": temp_source}
        if temp_source == 0:
            out["water_temp_c"] = temp_c
        else:
            out["temp_c"] = temp_c
        return out

    if pgn == 127257:
        # Attitude: sid(u8), yaw(s16, 1e-4 rad), pitch(s16, 1e-4 rad), roll(s16, 1e-4 rad)
        yaw_raw = _opt_s16(data, 1)
        pitch_raw = _opt_s16(data, 3)
        roll_raw = _opt_s16(data, 5)
        return {
            "sid": data[0] if data else None,
            "yaw_deg": None if yaw_raw is None else round(math.degrees(yaw_raw * 1e-4), 2),
            "pitch_deg": None if pitch_raw is None else round(math.degrees(pitch_raw * 1e-4), 2),
            "roll_deg": None if roll_raw is None else round(math.degrees(roll_raw * 1e-4), 2),
        }

    if pgn == 127488:
        # Engine Parameters, Rapid Update: inst(u8), speed(u16, 0.25 rpm), boost(u16, 100 Pa), trim(s8, %)
        rpm_raw = _opt_u16(data, 1)
        boost_raw = _opt_u16(data, 3)
        trim_raw = struct.unpack_from("<b", data, 5)[0] if len(data) > 5 and data[5] != 0x7F else None
        return {
            "instance": data[0] if data else 0,
            "rpm": None if rpm_raw is None else round(rpm_raw * 0.25, 1),
            "boost_kpa": None if boost_raw is None else round(boost_raw * 0.1, 1),
            "tilt_trim_pct": trim_raw,
        }

    if pgn == 127489:
        # Engine Parameters, Dynamic (26 bytes Fast-Packet)
        if len(data) < 22:
            return None
        oil_p_raw = _opt_u16(data, 1)
        oil_t_raw = _opt_u16(data, 3)
        cool_t_raw = _opt_u16(data, 5)
        alt_v_raw = _opt_s16(data, 7)
        fuel_r_raw = _opt_s16(data, 9)
        hours_raw = _opt_u32(data, 11)
        cool_p_raw = _opt_u16(data, 15)
        fuel_p_raw = _opt_u16(data, 17)
        status1 = struct.unpack_from("<H", data, 20)[0] if len(data) >= 22 else 0
        status2 = struct.unpack_from("<H", data, 22)[0] if len(data) >= 24 else 0
        return {
            "instance": data[0],
            "oil_pressure_kpa": None if oil_p_raw is None else round(oil_p_raw * 0.1, 1),
            "oil_temp_c": None if oil_t_raw is None else round(oil_t_raw * 0.1 - 273.15, 1),
            "coolant_temp_c": None if cool_t_raw is None else round(cool_t_raw * 0.01 - 273.15, 1),
            "alternator_v": None if alt_v_raw is None else round(alt_v_raw * 0.01, 2),
            "fuel_rate_lph": None if fuel_r_raw is None else round(fuel_r_raw * 0.1, 1),
            "engine_hours": None if hours_raw is None else round(hours_raw / 3600.0, 1),
            "coolant_pressure_kpa": None if cool_p_raw is None else round(cool_p_raw * 0.1, 1),
            "fuel_pressure_kpa": None if fuel_p_raw is None else round(fuel_p_raw * 1.0, 1),
            "discrete_status_1": status1,
            "discrete_status_2": status2,
        }

    if pgn == 127505:
        # Fluid Level: inst(low 4 bits) | type(high 4 bits), level(s16, 0.004%), capacity(u32, 0.1 L)
        if len(data) < 3:
            return None
        instance = data[0] & 0x0F
        fluid_type_code = (data[0] >> 4) & 0x0F
        level_raw = _opt_s16(data, 1)
        cap_raw = _opt_u32(data, 3)
        return {
            "instance": instance,
            "fluid_type_code": fluid_type_code,
            "fluid_type": FLUID_TYPES.get(fluid_type_code, f"type_{fluid_type_code}"),
            "level_pct": None if level_raw is None else round(level_raw * 0.004, 1),
            "capacity_l": None if cap_raw is None else round(cap_raw * 0.1, 1),
        }

    if pgn == 127508:
        # Battery Status: inst(u8), voltage(s16, 0.01 V), current(s16, 0.1 A), temp(u16, 0.01 K), sid(u8)
        volt_raw = _opt_s16(data, 1)
        curr_raw = _opt_s16(data, 3)
        temp_raw = _opt_u16(data, 5)
        return {
            "instance": data[0] if data else 0,
            "voltage_v": None if volt_raw is None else round(volt_raw * 0.01, 2),
            "current_a": None if curr_raw is None else round(curr_raw * 0.1, 1),
            "temp_c": None if temp_raw is None else round(temp_raw * 0.01 - 273.15, 1),
        }

    if pgn == 130576:
        # Small Craft Status (Trim Tabs): port(s8, %), starboard(s8, %)
        if len(data) < 2:
            return None
        port_raw = struct.unpack_from("<b", data, 0)[0]
        stbd_raw = struct.unpack_from("<b", data, 1)[0]
        return {
            "port_tab_pct": None if port_raw == 0x7F else port_raw,
            "starboard_tab_pct": None if stbd_raw == 0x7F else stbd_raw,
        }

    if pgn == 129026:
        # COG & SOG, Rapid Update: sid(u8), cog_ref(2 bits), cog(u16, 1e-4 rad), sog(u16, 0.01 m/s)
        cog_raw = _opt_u16(data, 2)
        sog_raw = _opt_u16(data, 4)
        return {
            "sid": data[0] if data else None,
            "cog_deg": None if cog_raw is None else round(math.degrees(cog_raw * 1e-4), 1),
            "sog_mps": None if sog_raw is None else round(sog_raw * 0.01, 2),
        }

    if pgn == 129025:
        # Position, Rapid Update: lat(s32, 1e-7 deg), lon(s32, 1e-7 deg)
        lat_raw = _opt_s32(data, 0)
        lon_raw = _opt_s32(data, 4)
        return {
            "lat": None if lat_raw is None else round(lat_raw * 1e-7, 6),
            "lon": None if lon_raw is None else round(lon_raw * 1e-7, 6),
        }

    return None


# --- PGN payload encoders (used by simulator and round-trip unit tests) ---


def encode_water_depth(depth_m: float, offset_m: float = 0.30, range_m: float = 100.0, sid: int = 0) -> bytes:
    return struct.pack(
        "<BIhB",
        sid & 0xFF,
        max(0, int(round(depth_m / 0.01))),
        int(round(offset_m / 0.001)),
        min(254, max(0, int(round(range_m / 10.0)))),
    )


def encode_boat_speed(stw_mps: float, sog_mps: float | None = None, sensor_type: int = 0, sid: int = 0) -> bytes:
    sog_raw = NA_U16 if sog_mps is None else max(0, int(round(sog_mps / 0.01)))
    return struct.pack(
        "<BHHB",
        sid & 0xFF,
        max(0, int(round(stw_mps / 0.01))),
        sog_raw,
        sensor_type & 0xFF,
    ) + b"\xff\xff"


def encode_env_legacy(water_temp_c: float, air_temp_c: float = 26.0, sid: int = 0) -> bytes:
    return struct.pack(
        "<BHHH",
        sid & 0xFF,
        int(round((water_temp_c + 273.15) / 0.01)),
        int(round((air_temp_c + 273.15) / 0.01)),
        NA_U16,
    ) + b"\xff"


def encode_env_params(water_temp_c: float, sid: int = 0) -> bytes:
    return struct.pack(
        "<BBHHH",
        sid & 0xFF,
        0xC0 | 0x00,  # temp_source=0 (sea/water), humidity_source=3 (NA)
        int(round((water_temp_c + 273.15) / 0.01)),
        NA_U16,
        NA_U16,
    )


def encode_temp_ext(water_temp_c: float, instance: int = 0, temp_source: int = 0, sid: int = 0) -> bytes:
    raw24 = int(round((water_temp_c + 273.15) / 0.001))
    return bytes([
        sid & 0xFF,
        instance & 0xFF,
        temp_source & 0xFF,
        raw24 & 0xFF,
        (raw24 >> 8) & 0xFF,
        (raw24 >> 16) & 0xFF,
        0xFF,
        0xFF,
    ])


def encode_attitude(yaw_deg: float, pitch_deg: float, roll_deg: float, sid: int = 0) -> bytes:
    return struct.pack(
        "<BhhhB",
        sid & 0xFF,
        int(round(math.radians(yaw_deg) / 1e-4)),
        int(round(math.radians(pitch_deg) / 1e-4)),
        int(round(math.radians(roll_deg) / 1e-4)),
        0xFF,
    )


def encode_engine_rapid(rpm: float, boost_kpa: float = 0.0, tilt_trim_pct: int = 0, instance: int = 0) -> bytes:
    return struct.pack(
        "<BHHbH",
        instance & 0xFF,
        max(0, int(round(rpm / 0.25))),
        max(0, int(round(boost_kpa / 0.1))),
        max(-127, min(126, int(tilt_trim_pct))),
        NA_U16,
    )


def encode_engine_dynamic(
    oil_pressure_kpa: float,
    oil_temp_c: float,
    coolant_temp_c: float,
    alternator_v: float,
    fuel_rate_lph: float,
    engine_hours: float,
    status1: int = 0,
    status2: int = 0,
    instance: int = 0,
) -> bytes:
    return struct.pack(
        "<BHHHhHIHHBHHBB",
        instance & 0xFF,
        max(0, int(round(oil_pressure_kpa / 0.1))),
        max(0, int(round((oil_temp_c + 273.15) / 0.1))),
        max(0, int(round((coolant_temp_c + 273.15) / 0.01))),
        int(round(alternator_v / 0.01)),
        int(round(fuel_rate_lph / 0.1)),
        max(0, int(round(engine_hours * 3600.0))),
        NA_U16,  # coolant pressure
        NA_U16,  # fuel pressure
        NA_U8,   # reserved
        status1 & 0xFFFF,
        status2 & 0xFFFF,
        NA_U8,   # engine load
        NA_U8,   # engine torque
    )


def encode_fluid_level(instance: int, fluid_type_code: int, level_pct: float, capacity_l: float) -> bytes:
    return struct.pack(
        "<BhIB",
        ((fluid_type_code & 0x0F) << 4) | (instance & 0x0F),
        int(round(level_pct / 0.004)),
        max(0, int(round(capacity_l / 0.1))),
        0xFF,
    )


def encode_battery_status(voltage_v: float, current_a: float = 0.0, temp_c: float = 25.0, instance: int = 0, sid: int = 0) -> bytes:
    return struct.pack(
        "<BhhHB",
        instance & 0xFF,
        int(round(voltage_v / 0.01)),
        int(round(current_a / 0.1)),
        int(round((temp_c + 273.15) / 0.01)),
        sid & 0xFF,
    )


def encode_trim_tabs(port_pct: int, starboard_pct: int) -> bytes:
    return struct.pack(
        "<bb",
        max(-100, min(100, int(port_pct))),
        max(-100, min(100, int(starboard_pct))),
    ).ljust(8, b"\xff")


def encode_cog_sog(cog_deg: float, sog_mps: float, sid: int = 0) -> bytes:
    return struct.pack(
        "<BBHH",
        sid & 0xFF,
        0xFC | 0x00,  # True COG ref
        int(round(math.radians(cog_deg) / 1e-4)),
        max(0, int(round(sog_mps / 0.01))),
    ).ljust(8, b"\xff")


def encode_position(lat: float, lon: float) -> bytes:
    return struct.pack("<ii", int(round(lat / 1e-7)), int(round(lon / 1e-7)))
