"""SAE J1939 protocol decoding, BAM multi-packet reassembly, and Indmar Raptor simulator."""

from __future__ import annotations

from dataclasses import dataclass
import math
import struct
import time
from typing import Any

from .protocol import CanFrame, NA_U8, NA_U16, NA_U32, build_can_id

# Standard SAE J1939 PGNs observed on Indmar Raptor / EControls 3G/4G/GCP engines
KNOWN_J1939_PGNS: dict[int, tuple[str, bool]] = {
    59392: ("ISO Acknowledgement", False),
    59904: ("ISO Request (PGNREQ)", False),
    60160: ("TP.DT (BAM/RTS Data Transfer)", False),
    60416: ("TP.CM (BAM/RTS Connection Mgmt)", False),
    60928: ("ISO Address Claim", False),
    61184: ("Proprietary A (EControls/OEM)", False),
    61443: ("EEC2 (Engine Load / Throttle)", False),
    61444: ("EEC1 (Engine RPM / Torque)", False),
    65226: ("DM1 (Active DTCs)", True),
    65227: ("DM2 (Previously Active DTCs)", True),
    65253: ("HOURS (Engine Hours)", False),
    65257: ("LFC (Trip / Total Fuel Used)", False),
    65262: ("ET1 (Coolant / Oil Temp)", False),
    65263: ("EFL/P1 (Oil / Fuel / Coolant Press)", False),
    65265: ("CCVS1 (Cruise / Speed)", False),
    65266: ("LFE1 (Fuel Rate / Economy)", False),
    65270: ("IC1 (Boost / Intake Temp)", False),
    65271: ("VEP1 (Battery / Alternator Volt)", False),
}

# Indmar Raptor / EControls common SPN descriptions (from forum & Bakes Online references)
INDMAR_SPNS: dict[int, str] = {
    84: "Vehicle/Boat Speed",
    91: "Accelerator/Throttle Position",
    92: "Engine Percent Load",
    94: "Fuel Delivery Pressure",
    100: "Engine Oil Pressure",
    102: "Boost Pressure",
    105: "Intake Manifold Temp",
    109: "Coolant Pressure",
    110: "Engine Coolant Temp",
    158: "Keyswitch Battery Potential",
    168: "Battery Potential",
    175: "Engine Oil Temp",
    183: "Fuel Rate",
    190: "Engine Speed",
    247: "Total Engine Hours",
    513: "Actual Engine % Torque",
    1324: "Cylinder 2 Catalyst-Damaging Misfire",
    3050: "Bank 1 Catalyst Inactive",
    3051: "Bank 2 Catalyst Inactive",
    3256: "Bank 1 O2 Sensor",
    3266: "Bank 2 Post-Cat O2 Sensor (P/N 596100)",
    4236: "Bank 1 Short-Term O2 Fuel Trim",
    4238: "Bank 2 Short-Term O2 Fuel Trim",
}

J1939_FMIS: dict[int, str] = {
    0: "Data valid, above normal (most severe)",
    1: "Data valid, below normal (most severe)",
    2: "Erratic / intermittent / incorrect",
    3: "Voltage above normal / shorted high",
    4: "Voltage below normal / shorted low",
    5: "Current below normal / open circuit",
    6: "Current above normal / grounded",
    11: "Root cause not known",
    15: "High (least severe)",
    17: "Low (least severe)",
    31: "Condition exists",
}


def describe_dtc(spn: int, fmi: int) -> str:
    """Return human-readable description for a J1939 SPN/FMI code."""
    spn_desc = INDMAR_SPNS.get(spn, f"SPN {spn}")
    fmi_desc = J1939_FMIS.get(fmi, f"FMI {fmi}")
    return f"{spn_desc} ({fmi_desc})"


@dataclass
class _BamSession:
    pgn: int
    total_bytes: int
    total_packets: int
    next_seq: int
    buf: bytearray
    started_at: float


class J1939BamReassembler:
    """Reassembles J1939 BAM (Broadcast Announce Message) multi-packet messages."""

    def __init__(self, timeout_s: float = 2.0) -> None:
        self._timeout_s = timeout_s
        self._sessions: dict[int, _BamSession] = {}

    def feed(self, src: int, pgn: int, data: bytes, timestamp: float) -> tuple[int, bytes] | None:
        """Feed TP.CM (60416) or TP.DT (60160). Returns (target_pgn, payload) when complete."""
        stale = [k for k, v in self._sessions.items() if timestamp - v.started_at > self._timeout_s]
        for k in stale:
            del self._sessions[k]

        if pgn == 60416 and len(data) >= 8:
            ctrl = data[0]
            if ctrl == 0x20:  # TP.CM_BAM
                total_bytes = data[1] | (data[2] << 8)
                total_packets = data[3]
                target_pgn = data[5] | (data[6] << 8) | (data[7] << 16)
                if 0 < total_bytes <= 1785 and total_packets > 0:
                    self._sessions[src] = _BamSession(
                        pgn=target_pgn,
                        total_bytes=total_bytes,
                        total_packets=total_packets,
                        next_seq=1,
                        buf=bytearray(),
                        started_at=timestamp,
                    )
            return None

        if pgn == 60160 and len(data) >= 2:
            session = self._sessions.get(src)
            if session is None:
                return None
            seq = data[0]
            if seq != session.next_seq:
                del self._sessions[src]
                return None
            session.buf.extend(data[1:8])
            session.next_seq += 1
            if session.next_seq > session.total_packets or len(session.buf) >= session.total_bytes:
                payload = bytes(session.buf[: session.total_bytes])
                target_pgn = session.pgn
                del self._sessions[src]
                return target_pgn, payload
            return None

        return None


def encode_j1939_bam(target_pgn: int, payload: bytes, src: int = 0) -> list[CanFrame]:
    """Encode a >8-byte J1939 payload as TP.CM_BAM (60416) + TP.DT (60160) frames."""
    total_bytes = len(payload)
    total_packets = (total_bytes + 6) // 7
    cm = bytes([
        0x20,
        total_bytes & 0xFF,
        (total_bytes >> 8) & 0xFF,
        total_packets & 0xFF,
        0xFF,
        target_pgn & 0xFF,
        (target_pgn >> 8) & 0xFF,
        (target_pgn >> 16) & 0xFF,
    ])
    frames = [CanFrame(timestamp=0.0, can_id=build_can_id(7, 60416, src), data=cm)]
    for i in range(total_packets):
        chunk = payload[i * 7 : i * 7 + 7].ljust(7, b"\xff")
        frames.append(
            CanFrame(
                timestamp=0.0,
                can_id=build_can_id(7, 60160, src),
                data=bytes([i + 1]) + chunk,
            )
        )
    return frames


def _j1939_u8(data: bytes, offset: int) -> int | None:
    if len(data) <= offset or data[offset] >= 0xFE:
        return None
    return data[offset]


def _j1939_u16(data: bytes, offset: int) -> int | None:
    if len(data) < offset + 2:
        return None
    val = struct.unpack_from("<H", data, offset)[0]
    return None if val >= 0xFE00 else val


def _j1939_u32(data: bytes, offset: int) -> int | None:
    if len(data) < offset + 4:
        return None
    val = struct.unpack_from("<I", data, offset)[0]
    return None if val >= 0xFE000000 else val


def decode_dm_dtcs(data: bytes) -> dict[str, Any]:
    """Decode J1939 DM1 (65226) or DM2 (65227) lamp status and SPN/FMI fault list."""
    if len(data) < 6:
        return {"lamp_status": 0, "dtcs": []}
    lamps = data[0]
    dtcs: list[dict[str, Any]] = []
    offset = 2
    while offset + 4 <= len(data):
        b0, b1, b2, b3 = data[offset : offset + 4]
        offset += 4
        if b0 == 0 and b1 == 0 and b2 == 0 and b3 == 0:
            continue
        if b0 == 0xFF and b1 == 0xFF and b2 == 0xFF and b3 == 0xFF:
            continue
        spn = b0 | (b1 << 8) | ((b2 & 0xE0) << 11)
        fmi = b2 & 0x1F
        oc = b3 & 0x7F
        dtcs.append({
            "spn": spn,
            "fmi": fmi,
            "oc": oc,
            "description": describe_dtc(spn, fmi),
        })
    return {
        "lamp_status": lamps,
        "mil_on": bool(lamps & 0x03),
        "rsl_on": bool((lamps >> 2) & 0x03),
        "awl_on": bool((lamps >> 4) & 0x03),
        "pl_on": bool((lamps >> 6) & 0x03),
        "dtcs": dtcs,
    }


def decode_j1939_pgn(pgn: int, data: bytes) -> dict[str, Any] | None:
    """Decode standard SAE J1939 engine PGNs. Returns None if unknown."""
    if pgn == 61444:  # EEC1
        trq = _j1939_u8(data, 2)
        rpm_raw = _j1939_u16(data, 3)
        return {
            "torque_pct": None if trq is None else trq - 125,
            "rpm": None if rpm_raw is None else round(rpm_raw * 0.125, 1),
        }

    if pgn == 61443:  # EEC2
        thr = _j1939_u8(data, 1)
        load = _j1939_u8(data, 2)
        return {
            "throttle_pct": None if thr is None else round(thr * 0.4, 1),
            "engine_load_pct": None if load is None else load,
        }

    if pgn == 65262:  # ET1
        cool = _j1939_u8(data, 0)
        oil_t = _j1939_u16(data, 2)
        return {
            "coolant_temp_c": None if cool is None else round(cool - 40.0, 1),
            "oil_temp_c": None if oil_t is None else round(oil_t * 0.03125 - 273.0, 1),
        }

    if pgn == 65263:  # EFL/P1
        fuel_p = _j1939_u8(data, 0)
        oil_p = _j1939_u8(data, 3)
        cool_p = _j1939_u8(data, 6)
        return {
            "fuel_pressure_kpa": None if fuel_p is None else round(fuel_p * 4.0, 1),
            "oil_pressure_kpa": None if oil_p is None else round(oil_p * 4.0, 1),
            "coolant_pressure_kpa": None if cool_p is None else round(cool_p * 2.0, 1),
        }

    if pgn == 65266:  # LFE1
        rate = _j1939_u16(data, 0)
        return {
            "fuel_rate_lph": None if rate is None else round(rate * 0.05, 1),
        }

    if pgn == 65271:  # VEP1
        batt = _j1939_u16(data, 4)
        keysw = _j1939_u16(data, 6)
        return {
            "battery_v": None if batt is None else round(batt * 0.05, 2),
            "keyswitch_v": None if keysw is None else round(keysw * 0.05, 2),
        }

    if pgn == 65253:  # HOURS
        hrs = _j1939_u32(data, 0)
        return {
            "engine_hours": None if hrs is None else round(hrs * 0.05, 1),
        }

    if pgn == 65257:  # LFC
        trip = _j1939_u32(data, 0)
        total = _j1939_u32(data, 4)
        return {
            "trip_fuel_l": None if trip is None else round(trip * 0.5, 1),
            "total_fuel_l": None if total is None else round(total * 0.5, 1),
        }

    if pgn == 65270:  # IC1
        boost = _j1939_u8(data, 1)
        intake = _j1939_u8(data, 2)
        return {
            "boost_kpa": None if boost is None else round(boost * 2.0, 1),
            "intake_temp_c": None if intake is None else round(intake - 40.0, 1),
        }

    if pgn == 65265:  # CCVS1
        spd = _j1939_u16(data, 1)
        return {
            "sog_mps": None if spd is None else round((spd / 256.0) / 3.6, 2),
        }

    if pgn in (65226, 65227):  # DM1 / DM2
        return decode_dm_dtcs(data)

    return None


# --- J1939 encoders (for simulator and round-trip unit tests) ---


def encode_j1939_eec1(rpm: float, torque_pct: int = 35) -> bytes:
    return struct.pack(
        "<BBBHBBB",
        0xFF,
        0xFF,
        max(0, min(250, torque_pct + 125)),
        max(0, int(round(rpm / 0.125))),
        0xFF,
        0xFF,
        0xFF,
    )


def encode_j1939_eec2(throttle_pct: float, load_pct: int) -> bytes:
    return bytes([
        0xFF,
        max(0, min(250, int(round(throttle_pct / 0.4)))),
        max(0, min(250, int(load_pct))),
        0xFF, 0xFF, 0xFF, 0xFF, 0xFF,
    ])


def encode_j1939_et1(coolant_temp_c: float, oil_temp_c: float = 86.0) -> bytes:
    oil_raw = max(0, int(round((oil_temp_c + 273.0) / 0.03125)))
    return struct.pack(
        "<BBHBBBB",
        max(0, min(250, int(round(coolant_temp_c + 40.0)))),
        0xFF,
        oil_raw,
        0xFF, 0xFF, 0xFF, 0xFF,
    )


def encode_j1939_eflp1(oil_pressure_kpa: float, fuel_pressure_kpa: float = 400.0, coolant_pressure_kpa: float = 80.0) -> bytes:
    return bytes([
        max(0, min(250, int(round(fuel_pressure_kpa / 4.0)))),
        0xFF,
        0xFF,
        max(0, min(250, int(round(oil_pressure_kpa / 4.0)))),
        0xFF,
        0xFF,
        max(0, min(250, int(round(coolant_pressure_kpa / 2.0)))),
        0xFF,
    ])


def encode_j1939_lfe1(fuel_rate_lph: float) -> bytes:
    return struct.pack("<H", max(0, int(round(fuel_rate_lph / 0.05)))).ljust(8, b"\xff")


def encode_j1939_vep1(battery_v: float, keyswitch_v: float | None = None) -> bytes:
    kv = battery_v if keyswitch_v is None else keyswitch_v
    return struct.pack(
        "<BBBBHH",
        0xFF, 0xFF, 0xFF, 0xFF,
        max(0, int(round(battery_v / 0.05))),
        max(0, int(round(kv / 0.05))),
    )


def encode_j1939_hours(engine_hours: float) -> bytes:
    return struct.pack("<II", max(0, int(round(engine_hours / 0.05))), NA_U32)


def encode_j1939_ic1(boost_kpa: float, intake_temp_c: float = 34.0) -> bytes:
    return bytes([
        0xFF,
        max(0, min(250, int(round(boost_kpa / 2.0)))),
        max(0, min(250, int(round(intake_temp_c + 40.0)))),
        0xFF, 0xFF, 0xFF, 0xFF, 0xFF,
    ])


def encode_j1939_dm(dtcs: list[tuple[int, int, int]], lamp_status: int = 0) -> bytes:
    """Encode DM1/DM2 payload from list of (spn, fmi, occurrence_count)."""
    out = bytearray([lamp_status & 0xFF, 0x00])
    if not dtcs:
        out.extend(bytes([0, 0, 0, 0, 0xFF, 0xFF]))
        return bytes(out)
    for spn, fmi, oc in dtcs:
        b0 = spn & 0xFF
        b1 = (spn >> 8) & 0xFF
        b2 = (((spn >> 11) & 0xE0) | (fmi & 0x1F)) & 0xFF
        b3 = oc & 0x7F
        out.extend(bytes([b0, b1, b2, b3]))
    if len(out) < 8:
        out.extend(b"\xff" * (8 - len(out)))
    return bytes(out)


class IndmarJ1939Simulator:
    """Emits realistic SAE J1939 frames for a 2019 Indmar Raptor 400 (EControls ECM)."""

    def __init__(self, scenario: str = "surf", start_time: float | None = None) -> None:
        self.scenario = scenario
        self._start = time.monotonic() if start_time is None else start_time
        self._tick = 0

    def next_burst(self, timestamp: float | None = None) -> list[CanFrame]:
        ts = time.monotonic() if timestamp is None else timestamp
        elapsed = max(0.0, ts - self._start)
        w = math.sin(elapsed * 0.7)
        self._tick += 1

        if self.scenario == "cruise":
            rpm, load, thr, oil_p, cool_c, fr = 3820 + 60 * w, 58, 42.0, 392.0, 76.0, 36.5
            dtcs: list[tuple[int, int, int]] = []
            lamp = 0x00
        elif self.scenario == "fault":
            rpm, load, thr, oil_p, cool_c, fr = 740 + 20 * w, 24, 2.0, 248.0, 74.0, 3.8
            # Bank 2 Catalyst Inactive (SPN 3051 FMI 11) + Bank 2 Post-Cat O2 (SPN 3266 FMI 5)
            dtcs = [(3051, 11, 3), (3266, 5, 1)]
            lamp = 0x10  # Amber warning lamp on
        elif self.scenario == "shallow":
            rpm, load, thr, oil_p, cool_c, fr = 1450 + 30 * w, 30, 14.0, 296.0, 74.0, 9.8
            dtcs = []
            lamp = 0x00
        else:  # surf or cycle
            if self.scenario == "cycle" and (elapsed % 30.0) >= 22.0:
                rpm, load, thr, oil_p, cool_c, fr = 730 + 20 * w, 22, 1.5, 244.0, 73.0, 3.4
                dtcs = [(3051, 11, 2)]
                lamp = 0x10
            else:
                rpm, load, thr, oil_p, cool_c, fr = 3250 + 50 * w, 68, 48.0, 360.0, 75.0, 28.4
                dtcs = []
                lamp = 0x00

        frames: list[CanFrame] = [
            CanFrame(ts, build_can_id(3, 61444, 0), encode_j1939_eec1(rpm, torque_pct=load - 4)),
            CanFrame(ts, build_can_id(3, 61443, 0), encode_j1939_eec2(thr, load_pct=load)),
        ]

        if self._tick % 5 == 1:
            frames.append(CanFrame(ts, build_can_id(6, 65262, 0), encode_j1939_et1(cool_c, cool_c + 11.0)))
            frames.append(CanFrame(ts, build_can_id(6, 65263, 0), encode_j1939_eflp1(oil_p)))
            frames.append(CanFrame(ts, build_can_id(6, 65266, 0), encode_j1939_lfe1(fr)))
            frames.append(CanFrame(ts, build_can_id(6, 65271, 0), encode_j1939_vep1(13.90)))
            frames.append(CanFrame(ts, build_can_id(6, 65253, 0), encode_j1939_hours(360.4 + elapsed / 3600.0)))
            frames.append(CanFrame(ts, build_can_id(6, 65270, 0), encode_j1939_ic1(0.0, 35.0)))

            dm_payload = encode_j1939_dm(dtcs, lamp_status=lamp)
            if len(dm_payload) <= 8:
                frames.append(CanFrame(ts, build_can_id(6, 65226, 0), dm_payload))
            else:
                for f in encode_j1939_bam(65226, dm_payload, src=0):
                    frames.append(CanFrame(ts, f.can_id, f.data))

            # Simulated EControls proprietary frame for sniffer testing
            frames.append(
                CanFrame(
                    ts,
                    build_can_id(6, 61184, 0, dst=0xFF),
                    bytes([0xE1, 0x04, int(load) & 0xFF, self._tick & 0xFF, 0x00, 0x00, 0x00, 0xAA]),
                )
            )
        return frames
