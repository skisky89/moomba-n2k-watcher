"""Unit and integration tests for the Moomba Craz NMEA 2000 bus watcher."""

from __future__ import annotations

import json
from pathlib import Path
import socket
import sys
import tempfile
import time
import unittest

BUS_WATCHER_DIR = Path(__file__).resolve().parent.parent
if str(BUS_WATCHER_DIR) not in sys.path:
    sys.path.insert(0, str(BUS_WATCHER_DIR))

from n2k.protocol import (  # noqa: E402
    CanFrame,
    FastPacketReassembler,
    build_can_id,
    decode_pgn,
    encode_attitude,
    encode_battery_status,
    encode_boat_speed,
    encode_cog_sog,
    encode_engine_dynamic,
    encode_engine_rapid,
    encode_env_legacy,
    encode_env_params,
    encode_fast_packet,
    encode_fluid_level,
    encode_position,
    encode_temp_ext,
    encode_trim_tabs,
    encode_water_depth,
    parse_can_id,
)
from n2k.simulator import MoombaCrazSimulator  # noqa: E402
from n2k.sniffer import JsonlLogger, PgnTracker, TelemetryAggregator, replay_jsonl  # noqa: E402
from n2k.transports import TcpBridgeServer  # noqa: E402


class TestCanIdAndFastPacket(unittest.TestCase):
    def test_pdu2_round_trip(self) -> None:
        cid = build_can_id(priority=3, pgn=128267, src=15)
        parsed = parse_can_id(cid)
        self.assertEqual(parsed.priority, 3)
        self.assertEqual(parsed.pgn, 128267)
        self.assertEqual(parsed.src, 15)
        self.assertEqual(parsed.dst, 0xFF)

    def test_pdu1_round_trip(self) -> None:
        cid = build_can_id(priority=6, pgn=59904, src=42, dst=15)
        parsed = parse_can_id(cid)
        self.assertEqual(parsed.priority, 6)
        self.assertEqual(parsed.pgn, 59904)
        self.assertEqual(parsed.src, 42)
        self.assertEqual(parsed.dst, 15)

    def test_fast_packet_interleaved_sources(self) -> None:
        payload_a = encode_engine_dynamic(358.0, 86.0, 75.5, 13.92, 28.4, 245.3, status1=0x0002, instance=0)
        payload_b = encode_engine_dynamic(310.0, 82.0, 72.0, 14.05, 18.0, 102.5, status1=0x0000, instance=1)
        frames_a = encode_fast_packet(seq=3, payload=payload_a)
        frames_b = encode_fast_packet(seq=5, payload=payload_b)

        reasm = FastPacketReassembler()
        out_a = None
        out_b = None
        for idx in range(max(len(frames_a), len(frames_b))):
            if idx < len(frames_a):
                res = reasm.feed(0, 127489, frames_a[idx], 10.0 + idx * 0.01)
                if res is not None:
                    out_a = res
            if idx < len(frames_b):
                res = reasm.feed(1, 127489, frames_b[idx], 10.0 + idx * 0.01)
                if res is not None:
                    out_b = res

        self.assertEqual(out_a, payload_a)
        self.assertEqual(out_b, payload_b)

    def test_fast_packet_drops_out_of_order(self) -> None:
        payload = encode_engine_dynamic(350.0, 80.0, 74.0, 13.8, 20.0, 100.0)
        frames = encode_fast_packet(seq=1, payload=payload)
        reasm = FastPacketReassembler()
        self.assertIsNone(reasm.feed(0, 127489, frames[0], 1.0))
        # Skip frame 1 and send frame 2 -> dropped cleanly
        self.assertIsNone(reasm.feed(0, 127489, frames[2], 1.01))
        # Subsequent fresh sequence succeeds
        out = None
        for f in encode_fast_packet(seq=2, payload=payload):
            out = reasm.feed(0, 127489, f, 1.05)
        self.assertEqual(out, payload)


class TestPgnDecoders(unittest.TestCase):
    def test_dst810_pgns(self) -> None:
        d = decode_pgn(128267, encode_water_depth(5.62, offset_m=0.30, range_m=100.0))
        assert d is not None
        self.assertAlmostEqual(d["depth_m"], 5.62, places=2)
        self.assertAlmostEqual(d["offset_m"], 0.30, places=3)

        spd = decode_pgn(128259, encode_boat_speed(5.01, sog_mps=5.12))
        assert spd is not None
        self.assertAlmostEqual(spd["stw_mps"], 5.01, places=2)
        self.assertAlmostEqual(spd["sog_mps"], 5.12, places=2)

        t1 = decode_pgn(130310, encode_env_legacy(23.4))
        t2 = decode_pgn(130311, encode_env_params(23.4))
        t3 = decode_pgn(130316, encode_temp_ext(23.4))
        for t in (t1, t2, t3):
            assert t is not None
            self.assertAlmostEqual(t["water_temp_c"], 23.4, places=1)

        att = decode_pgn(127257, encode_attitude(142.0, 6.0, 6.5))
        assert att is not None
        self.assertAlmostEqual(att["pitch_deg"], 6.0, places=1)
        self.assertAlmostEqual(att["roll_deg"], 6.5, places=1)

    def test_indmar_and_moomba_pgns(self) -> None:
        eng_r = decode_pgn(127488, encode_engine_rapid(3250.0, boost_kpa=12.5, tilt_trim_pct=10))
        assert eng_r is not None
        self.assertAlmostEqual(eng_r["rpm"], 3250.0, places=1)
        self.assertAlmostEqual(eng_r["boost_kpa"], 12.5, places=1)

        eng_d = decode_pgn(127489, encode_engine_dynamic(358.0, 86.5, 75.5, 13.92, 28.4, 245.3, status1=0x0008))
        assert eng_d is not None
        self.assertAlmostEqual(eng_d["oil_pressure_kpa"], 358.0, places=1)
        self.assertAlmostEqual(eng_d["coolant_temp_c"], 75.5, places=1)
        self.assertAlmostEqual(eng_d["alternator_v"], 13.92, places=2)
        self.assertAlmostEqual(eng_d["engine_hours"], 245.3, places=1)
        self.assertEqual(eng_d["discrete_status_1"], 0x0008)

        fuel = decode_pgn(127505, encode_fluid_level(0, 0, 78.0, 185.0))
        assert fuel is not None
        self.assertEqual(fuel["fluid_type"], "fuel")
        self.assertAlmostEqual(fuel["level_pct"], 78.0, places=1)

        ballast = decode_pgn(127505, encode_fluid_level(1, 5, 85.0, 400.0))
        assert ballast is not None
        self.assertEqual(ballast["instance"], 1)
        self.assertAlmostEqual(ballast["level_pct"], 85.0, places=1)

        batt = decode_pgn(127508, encode_battery_status(13.85, current_a=11.2, temp_c=27.0))
        assert batt is not None
        self.assertAlmostEqual(batt["voltage_v"], 13.85, places=2)

        tabs = decode_pgn(130576, encode_trim_tabs(0, 75))
        assert tabs is not None
        self.assertEqual(tabs["port_tab_pct"], 0)
        self.assertEqual(tabs["starboard_tab_pct"], 75)

        cog = decode_pgn(129026, encode_cog_sog(142.0, 5.1))
        assert cog is not None
        self.assertAlmostEqual(cog["cog_deg"], 142.0, places=1)
        self.assertAlmostEqual(cog["sog_mps"], 5.1, places=2)

        pos = decode_pgn(129025, encode_position(39.096848, -120.032351))
        assert pos is not None
        self.assertAlmostEqual(pos["lat"], 39.096848, places=5)
        self.assertAlmostEqual(pos["lon"], -120.032351, places=5)


class TestSnifferSimulatorAndTcp(unittest.TestCase):
    def test_unknown_pgn_byte_diff(self) -> None:
        tracker = PgnTracker()
        e1 = tracker.record(42, 130816, bytes([0x9F, 0x99, 0x01, 0x00, 0x55, 0x00, 0x00, 0xA5]), 1.0)
        self.assertFalse(e1.known)
        self.assertEqual(e1.diff_mask, bytes([0, 0, 0, 0, 0, 0, 0, 0]))
        e2 = tracker.record(42, 130816, bytes([0x9F, 0x99, 0x02, 0x00, 0x55, 0x10, 0x00, 0xA5]), 1.5)
        self.assertEqual(e2.diff_mask, bytes([0, 0, 1, 0, 0, 1, 0, 0]))
        self.assertAlmostEqual(e2.hz, 2.0, places=1)
        self.assertEqual(e2.to_sniffer_dict()["diff"], "0000010000010000")

    def test_simulator_aggregator_and_mtu_size(self) -> None:
        sim = MoombaCrazSimulator(scenario="surf", start_time=0.0)
        agg = TelemetryAggregator(start_time=0.0)
        for i in range(6):
            for frame in sim.next_burst(timestamp=i * 0.2):
                agg.process_frame(frame)

        snap = agg.build_snapshot(now=1.0)
        self.assertEqual(snap["v"], 1)
        self.assertIn("d", snap)
        self.assertIn("stw", snap)
        self.assertIn("wt", snap)
        self.assertIn("rol", snap)
        self.assertIn("pit", snap)
        self.assertIn("rpm", snap)
        self.assertIn("et", snap)
        self.assertIn("op", snap)
        self.assertIn("bv", snap)
        self.assertIn("eh", snap)
        self.assertEqual(snap["bp"], 100)
        self.assertEqual(snap["bs"], 85)
        self.assertEqual(snap["bc"], 100)
        self.assertEqual(snap["tp"], 0)
        self.assertEqual(snap["tsb"], 75)
        self.assertGreaterEqual(snap["pgns"], 12)

        raw_json = json.dumps(snap, separators=(",", ":")).encode("utf-8")
        self.assertLessEqual(len(raw_json), 244, f"Telemetry payload exceeds BLE MTU 247: {len(raw_json)} bytes")

        unknown = agg.tracker.sorted_entries(only_unknown=True)
        self.assertGreaterEqual(len(unknown), 2)

    def test_tcp_bridge_and_control_command(self) -> None:
        received_cmds: list[str] = []
        server = TcpBridgeServer(host="127.0.0.1", port=0, on_command=received_cmds.append)
        server.start()
        try:
            with socket.create_connection(("127.0.0.1", server.bound_port), timeout=2.0) as client:
                client.settimeout(2.0)
                time.sleep(0.05)
                server.broadcast("telemetry", {"v": 1, "ts": 100, "d": 4.2, "rpm": 3100})
                line = client.recv(1024).decode("utf-8").strip()
                msg = json.loads(line)
                self.assertEqual(msg["type"], "telemetry")
                self.assertEqual(msg["data"]["rpm"], 3100)
                client.sendall(b"sniff:unknown\n")
                time.sleep(0.1)
                self.assertIn("sniff:unknown", received_cmds)
        finally:
            server.stop()

    def test_jsonl_record_and_replay_round_trip(self) -> None:
        sim = MoombaCrazSimulator(scenario="shallow", start_time=0.0)
        frames = sim.next_burst(timestamp=0.2)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "capture.jsonl"
            with JsonlLogger(path) as log:
                for f in frames:
                    log.write(f)
            replayed = list(replay_jsonl(path))
            self.assertEqual(len(replayed), len(frames))
            self.assertEqual(replayed[0].can_id, frames[0].can_id)
            self.assertEqual(replayed[0].data, frames[0].data)


if __name__ == "__main__":
    unittest.main()
