"""Unit and integration tests for SAE J1939 decoding and Indmar Raptor simulator."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest

BUS_WATCHER_DIR = Path(__file__).resolve().parent.parent
if str(BUS_WATCHER_DIR) not in sys.path:
    sys.path.insert(0, str(BUS_WATCHER_DIR))

from n2k.j1939 import (  # noqa: E402
    IndmarJ1939Simulator,
    J1939BamReassembler,
    decode_j1939_pgn,
    describe_dtc,
    encode_j1939_bam,
    encode_j1939_dm,
    encode_j1939_eec1,
    encode_j1939_eec2,
    encode_j1939_eflp1,
    encode_j1939_et1,
    encode_j1939_hours,
    encode_j1939_ic1,
    encode_j1939_lfe1,
    encode_j1939_vep1,
)
from n2k.sniffer import TelemetryAggregator  # noqa: E402


class TestJ1939Decoders(unittest.TestCase):
    def test_standard_engine_pgns(self) -> None:
        eec1 = decode_j1939_pgn(61444, encode_j1939_eec1(3250.0, torque_pct=64))
        assert eec1 is not None
        self.assertAlmostEqual(eec1["rpm"], 3250.0, places=1)
        self.assertEqual(eec1["torque_pct"], 64)

        eec2 = decode_j1939_pgn(61443, encode_j1939_eec2(48.0, load_pct=68))
        assert eec2 is not None
        self.assertAlmostEqual(eec2["throttle_pct"], 48.0, places=1)
        self.assertEqual(eec2["engine_load_pct"], 68)

        et1 = decode_j1939_pgn(65262, encode_j1939_et1(75.0, oil_temp_c=86.0))
        assert et1 is not None
        self.assertAlmostEqual(et1["coolant_temp_c"], 75.0, places=1)
        self.assertAlmostEqual(et1["oil_temp_c"], 86.0, places=0)

        eflp1 = decode_j1939_pgn(65263, encode_j1939_eflp1(360.0, fuel_pressure_kpa=400.0, coolant_pressure_kpa=80.0))
        assert eflp1 is not None
        self.assertAlmostEqual(eflp1["oil_pressure_kpa"], 360.0, places=1)
        self.assertAlmostEqual(eflp1["fuel_pressure_kpa"], 400.0, places=1)
        self.assertAlmostEqual(eflp1["coolant_pressure_kpa"], 80.0, places=1)

        lfe1 = decode_j1939_pgn(65266, encode_j1939_lfe1(28.4))
        assert lfe1 is not None
        self.assertAlmostEqual(lfe1["fuel_rate_lph"], 28.4, places=1)

        vep1 = decode_j1939_pgn(65271, encode_j1939_vep1(13.9))
        assert vep1 is not None
        self.assertAlmostEqual(vep1["battery_v"], 13.9, places=2)

        hrs = decode_j1939_pgn(65253, encode_j1939_hours(360.4))
        assert hrs is not None
        self.assertAlmostEqual(hrs["engine_hours"], 360.4, places=1)

        ic1 = decode_j1939_pgn(65270, encode_j1939_ic1(12.0, intake_temp_c=35.0))
        assert ic1 is not None
        self.assertAlmostEqual(ic1["boost_kpa"], 12.0, places=1)
        self.assertAlmostEqual(ic1["intake_temp_c"], 35.0, places=1)

    def test_dm1_bam_reassembly_with_indmar_spns(self) -> None:
        raw_dm1 = encode_j1939_dm([(3051, 11, 3), (3266, 5, 1)], lamp_status=0x10)
        self.assertEqual(len(raw_dm1), 10)
        frames = encode_j1939_bam(65226, raw_dm1, src=0)
        self.assertEqual(len(frames), 3)

        reasm = J1939BamReassembler()
        result = None
        for idx, f in enumerate(frames):
            pgn = 60416 if idx == 0 else 60160
            res = reasm.feed(0, pgn, f.data, 1.0 + idx * 0.05)
            if res is not None:
                result = res

        assert result is not None
        target_pgn, payload = result
        self.assertEqual(target_pgn, 65226)
        decoded = decode_j1939_pgn(target_pgn, payload)
        assert decoded is not None
        self.assertTrue(decoded["awl_on"])
        self.assertEqual(len(decoded["dtcs"]), 2)
        self.assertEqual(decoded["dtcs"][0]["spn"], 3051)
        self.assertEqual(decoded["dtcs"][0]["fmi"], 11)
        self.assertIn("Bank 2 Catalyst", describe_dtc(3051, 11))
        self.assertEqual(decoded["dtcs"][1]["spn"], 3266)
        self.assertEqual(decoded["dtcs"][1]["fmi"], 5)
        self.assertIn("Bank 2 Post-Cat O2", describe_dtc(3266, 5))

    def test_simulator_fault_scenario_and_mtu_limit(self) -> None:
        sim = IndmarJ1939Simulator(scenario="fault", start_time=0.0)
        agg = TelemetryAggregator(start_time=0.0, protocol="j1939")
        for i in range(6):
            for frame in sim.next_burst(timestamp=i * 0.2):
                agg.process_frame(frame)

        snap = agg.build_snapshot(now=1.0)
        self.assertEqual(snap["bus"], "j1939")
        self.assertIn("rpm", snap)
        self.assertIn("fr", snap)
        self.assertIn("eld", snap)
        self.assertEqual(snap["spn"], 3051)
        self.assertEqual(snap["fmi"], 11)
        self.assertEqual(snap["engw"], 0x10)
        self.assertEqual(len(agg.active_dtcs), 2)

        raw = json.dumps(snap, separators=(",", ":")).encode("utf-8")
        self.assertLessEqual(len(raw), 244, f"J1939 payload exceeds BLE MTU 247: {len(raw)} bytes")


if __name__ == "__main__":
    unittest.main()
