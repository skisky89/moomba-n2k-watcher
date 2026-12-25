"""PGN tracking, changed-byte diff detection, telemetry aggregation, and JSONL replay."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import json
from pathlib import Path
import time
from typing import Any, Iterator

from .j1939 import (
    KNOWN_J1939_PGNS,
    J1939BamReassembler,
    decode_j1939_pgn,
)
from .protocol import (
    FAST_PACKET_PGNS,
    KNOWN_PGNS,
    CanFrame,
    FastPacketReassembler,
    decode_pgn,
    parse_can_id,
)


@dataclass
class PgnEntry:
    """Statistics and byte-diff state for a unique (src, pgn) pair on the bus."""

    pgn: int
    src: int
    known: bool
    name: str
    count: int = 0
    last_ts: float = 0.0
    last_data: bytes = b""
    diff_mask: bytes = b""
    _timestamps: deque[float] = field(default_factory=lambda: deque(maxlen=25))

    def update(self, data: bytes, timestamp: float) -> None:
        self.count += 1
        self.last_ts = timestamp
        self._timestamps.append(timestamp)
        if self.last_data:
            new_mask = bytearray(len(data))
            for i, b in enumerate(data):
                if i >= len(self.last_data) or self.last_data[i] != b:
                    new_mask[i] = 1
            self.diff_mask = bytes(new_mask)
        else:
            self.diff_mask = bytes(len(data))
        self.last_data = bytes(data)

    @property
    def hz(self) -> float:
        if len(self._timestamps) < 2:
            return 0.0
        span = self._timestamps[-1] - self._timestamps[0]
        if span <= 0:
            return 0.0
        return round((len(self._timestamps) - 1) / span, 1)

    def to_sniffer_dict(self, max_bytes: int = 16) -> dict[str, Any]:
        payload = self.last_data[:max_bytes]
        mask = self.diff_mask[:max_bytes]
        return {
            "pgn": self.pgn,
            "src": self.src,
            "known": self.known,
            "hz": self.hz,
            "hex": payload.hex(),
            "diff": mask.hex(),
        }


class PgnTracker:
    """Tracks every (src, pgn) seen on the NMEA 2000 or SAE J1939 bus with rolling frame rate."""

    def __init__(self, protocol: str = "n2k") -> None:
        if protocol not in ("n2k", "j1939"):
            raise ValueError(f"Unsupported protocol: {protocol}")
        self.protocol = protocol
        self._registry = KNOWN_J1939_PGNS if protocol == "j1939" else KNOWN_PGNS
        self.entries: dict[tuple[int, int], PgnEntry] = {}
        self._frame_times: deque[float] = deque(maxlen=500)

    def record(self, src: int, pgn: int, data: bytes, timestamp: float) -> PgnEntry:
        self._frame_times.append(timestamp)
        key = (src, pgn)
        entry = self.entries.get(key)
        if entry is None:
            info = self._registry.get(pgn)
            known = info is not None
            name = info[0] if info else f"Unknown / Proprietary ({pgn})"
            entry = PgnEntry(pgn=pgn, src=src, known=known, name=name)
            self.entries[key] = entry
        entry.update(data, timestamp)
        return entry

    def reset(self) -> None:
        self.entries.clear()
        self._frame_times.clear()

    @property
    def unique_pgn_count(self) -> int:
        return len({pgn for _, pgn in self.entries})

    @property
    def fps(self) -> int:
        if len(self._frame_times) < 2:
            return 0
        span = self._frame_times[-1] - self._frame_times[0]
        if span <= 0:
            return 0
        return int(round((len(self._frame_times) - 1) / span))

    def sorted_entries(self, only_unknown: bool = False, filter_pgns: set[int] | None = None) -> list[PgnEntry]:
        items = list(self.entries.values())
        if only_unknown:
            items = [e for e in items if not e.known]
        if filter_pgns:
            items = [e for e in items if e.pgn in filter_pgns]
        items.sort(key=lambda e: (e.known, e.pgn, e.src))
        return items


class TelemetryAggregator:
    """Consumes raw CAN frames (NMEA 2000 or J1939), tracks PGNs, and emits v1 JSON."""

    def __init__(self, start_time: float | None = None, protocol: str = "n2k") -> None:
        if protocol not in ("n2k", "j1939"):
            raise ValueError(f"Unsupported protocol: {protocol}")
        self.protocol = protocol
        self._start_time = time.monotonic() if start_time is None else start_time
        self.reassembler = FastPacketReassembler()
        self.bam_reassembler = J1939BamReassembler()
        self.tracker = PgnTracker(protocol=protocol)
        self.state: dict[str, Any] = {}
        self.active_dtcs: list[dict[str, Any]] = []

    def reset(self) -> None:
        self.tracker.reset()
        self.state.clear()
        self.active_dtcs.clear()

    def process_frame(self, frame: CanFrame) -> tuple[PgnEntry, dict[str, Any] | None] | None:
        """Process one CAN frame. Returns (PgnEntry, decoded_dict) when a message completes."""
        parsed = parse_can_id(frame.can_id)
        pgn = parsed.pgn
        src = parsed.src

        if self.protocol == "j1939":
            if pgn in (60416, 60160):
                self.tracker.record(src, pgn, frame.data, frame.timestamp)
                done = self.bam_reassembler.feed(src, pgn, frame.data, frame.timestamp)
                if done is None:
                    return None
                pgn, payload = done
            else:
                payload = frame.data
            entry = self.tracker.record(src, pgn, payload, frame.timestamp)
            decoded = decode_j1939_pgn(pgn, payload)
            if decoded is not None:
                self._merge_j1939(pgn, decoded)
            return entry, decoded

        if pgn in FAST_PACKET_PGNS:
            payload = self.reassembler.feed(src, pgn, frame.data, frame.timestamp)
            if payload is None:
                return None
        else:
            payload = frame.data

        entry = self.tracker.record(src, pgn, payload, frame.timestamp)
        decoded = decode_pgn(pgn, payload)
        if decoded is not None:
            self._merge_n2k(pgn, decoded)
        return entry, decoded

    def _merge_n2k(self, pgn: int, decoded: dict[str, Any]) -> None:
        if pgn == 128267:
            if decoded.get("depth_m") is not None:
                self.state["d"] = decoded["depth_m"]
            if decoded.get("offset_m") is not None:
                self.state["do"] = decoded["offset_m"]
        elif pgn == 128259:
            if decoded.get("stw_mps") is not None:
                self.state["stw"] = decoded["stw_mps"]
            if decoded.get("sog_mps") is not None:
                self.state["sog"] = decoded["sog_mps"]
        elif pgn in (130310, 130311, 130316):
            if decoded.get("water_temp_c") is not None:
                self.state["wt"] = decoded["water_temp_c"]
        elif pgn == 127257:
            if decoded.get("roll_deg") is not None:
                self.state["rol"] = decoded["roll_deg"]
            if decoded.get("pitch_deg") is not None:
                self.state["pit"] = decoded["pitch_deg"]
        elif pgn == 127488:
            if decoded.get("rpm") is not None:
                self.state["rpm"] = int(round(decoded["rpm"]))
        elif pgn == 127489:
            if decoded.get("coolant_temp_c") is not None:
                self.state["et"] = decoded["coolant_temp_c"]
            if decoded.get("oil_pressure_kpa") is not None:
                self.state["op"] = int(round(decoded["oil_pressure_kpa"]))
            if decoded.get("alternator_v") is not None:
                self.state["bv"] = decoded["alternator_v"]
            if decoded.get("engine_hours") is not None:
                self.state["eh"] = decoded["engine_hours"]
            if decoded.get("discrete_status_1") is not None:
                self.state["engw"] = int(decoded["discrete_status_1"])
        elif pgn == 127505:
            ftype = decoded.get("fluid_type_code")
            inst = decoded.get("instance")
            pct = decoded.get("level_pct")
            if pct is not None:
                rounded = int(round(pct)) if abs(pct - round(pct)) < 0.05 else round(pct, 1)
                if ftype == 0:
                    self.state["fl"] = round(pct, 1)
                elif ftype in (1, 5):
                    if inst == 0:
                        self.state["bp"] = rounded
                    elif inst == 1:
                        self.state["bs"] = rounded
                    elif inst == 2:
                        self.state["bc"] = rounded
        elif pgn == 127508:
            # Use house/engine battery instance 0 only if alternator voltage not set
            if decoded.get("instance") == 0 and decoded.get("voltage_v") is not None:
                self.state.setdefault("bv", decoded["voltage_v"])
        elif pgn == 130576:
            if decoded.get("port_tab_pct") is not None:
                self.state["tp"] = int(decoded["port_tab_pct"])
            if decoded.get("starboard_tab_pct") is not None:
                self.state["tsb"] = int(decoded["starboard_tab_pct"])
        elif pgn == 129026:
            if decoded.get("sog_mps") is not None:
                self.state["sog"] = decoded["sog_mps"]

    def _merge_j1939(self, pgn: int, decoded: dict[str, Any]) -> None:
        if pgn == 61444:
            if decoded.get("rpm") is not None:
                self.state["rpm"] = int(round(decoded["rpm"]))
            if decoded.get("torque_pct") is not None:
                self.state["trq"] = int(decoded["torque_pct"])
        elif pgn == 61443:
            if decoded.get("engine_load_pct") is not None:
                self.state["eld"] = int(decoded["engine_load_pct"])
            if decoded.get("throttle_pct") is not None:
                self.state["thr"] = round(float(decoded["throttle_pct"]), 1)
        elif pgn == 65262:
            if decoded.get("coolant_temp_c") is not None:
                self.state["et"] = decoded["coolant_temp_c"]
        elif pgn == 65263:
            if decoded.get("oil_pressure_kpa") is not None:
                self.state["op"] = int(round(decoded["oil_pressure_kpa"]))
        elif pgn == 65266:
            if decoded.get("fuel_rate_lph") is not None:
                self.state["fr"] = decoded["fuel_rate_lph"]
        elif pgn == 65271:
            if decoded.get("battery_v") is not None:
                self.state["bv"] = decoded["battery_v"]
        elif pgn == 65253:
            if decoded.get("engine_hours") is not None:
                self.state["eh"] = decoded["engine_hours"]
        elif pgn == 65265:
            if decoded.get("sog_mps") is not None:
                self.state["sog"] = decoded["sog_mps"]
        elif pgn == 65226:  # DM1 active faults
            self.state["engw"] = int(decoded.get("lamp_status", 0))
            dtcs = decoded.get("dtcs", [])
            self.active_dtcs = list(dtcs)
            if dtcs:
                self.state["spn"] = int(dtcs[0]["spn"])
                self.state["fmi"] = int(dtcs[0]["fmi"])
            else:
                self.state.pop("spn", None)
                self.state.pop("fmi", None)

    def build_snapshot(self, now: float | None = None) -> dict[str, Any]:
        """Build the compact BLE/TCP v1 telemetry snapshot dict (omits absent fields)."""
        t = time.monotonic() if now is None else now
        uptime_ms = max(0, int(round((t - self._start_time) * 1000)))
        snap: dict[str, Any] = {"v": 1, "ts": uptime_ms}
        if self.protocol == "j1939":
            snap["bus"] = "j1939"
        for key in (
            "d", "do", "stw", "sog", "wt", "rol", "pit",
            "rpm", "et", "op", "bv", "eh", "fl",
            "bp", "bs", "bc", "tp", "tsb",
            "fr", "eld", "trq", "thr", "spn", "fmi", "engw",
        ):
            if key in self.state and self.state[key] is not None:
                snap[key] = self.state[key]
        snap["pgns"] = self.tracker.unique_pgn_count
        snap["fps"] = self.tracker.fps
        return snap


class JsonlLogger:
    """Appends raw CAN frames to a JSONL capture file for offline replay."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fp = self.path.open("a", encoding="utf-8")

    def write(self, frame: CanFrame) -> None:
        parsed = parse_can_id(frame.can_id)
        record = {
            "ts": round(frame.timestamp, 6),
            "id": f"0x{frame.can_id:08x}",
            "pgn": parsed.pgn,
            "src": parsed.src,
            "data": frame.data.hex(),
        }
        self._fp.write(json.dumps(record, separators=(",", ":")) + "\n")
        self._fp.flush()

    def close(self) -> None:
        if not self._fp.closed:
            self._fp.close()

    def __enter__(self) -> "JsonlLogger":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def replay_jsonl(path: str | Path) -> Iterator[CanFrame]:
    """Yield CanFrame objects from a JSONL file recorded by JsonlLogger."""
    with Path(path).open("r", encoding="utf-8") as fp:
        for line in fp:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            raw_id = obj["id"]
            can_id = int(raw_id, 16) if isinstance(raw_id, str) else int(raw_id)
            yield CanFrame(
                timestamp=float(obj["ts"]),
                can_id=can_id,
                data=bytes.fromhex(obj["data"]),
            )
