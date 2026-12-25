#!/usr/bin/env python3
"""2019 Moomba Craz NMEA 2000 Bus Watcher, Simulator, Sniffer & TCP Bench Bridge."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time

# Allow running directly as `python3 bus-watcher/watcher.py`
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from n2k.j1939 import IndmarJ1939Simulator, describe_dtc  # noqa: E402
from n2k.simulator import MoombaCrazSimulator  # noqa: E402
from n2k.sniffer import JsonlLogger, PgnEntry, TelemetryAggregator, replay_jsonl  # noqa: E402
from n2k.transports import SocketCanReader, TcpBridgeServer  # noqa: E402


def _fmt_val(val: float | int | None, fmt: str = ".1f", suffix: str = "") -> str:
    if val is None:
        return "--"
    return f"{val:{fmt}}{suffix}"


def _fmt_bytes_with_diff(entry: PgnEntry, max_bytes: int = 8) -> str:
    parts: list[str] = []
    for i, b in enumerate(entry.last_data[:max_bytes]):
        changed = i < len(entry.diff_mask) and entry.diff_mask[i] == 1
        parts.append(f"{b:02x}{'*' if changed else ' '}")
    suffix = "…" if len(entry.last_data) > max_bytes else ""
    return "".join(parts).rstrip() + suffix


def render_dashboard(
    agg: TelemetryAggregator,
    source_label: str,
    tcp_info: str,
    only_unknown: bool,
    filter_pgns: set[int] | None,
    plain: bool,
) -> str:
    snap = agg.build_snapshot()
    d_m = snap.get("d")
    d_ft = d_m * 3.28084 if d_m is not None else None
    stw_mps = snap.get("stw")
    stw_mph = stw_mps * 2.23694 if stw_mps is not None else None
    sog_mps = snap.get("sog")
    sog_mph = sog_mps * 2.23694 if sog_mps is not None else None
    wt_c = snap.get("wt")
    wt_f = wt_c * 9.0 / 5.0 + 32.0 if wt_c is not None else None
    et_c = snap.get("et")
    et_f = et_c * 9.0 / 5.0 + 32.0 if et_c is not None else None
    op_kpa = snap.get("op")
    op_psi = op_kpa * 0.145038 if op_kpa is not None else None
    fr_lph = snap.get("fr")
    fr_gph = fr_lph * 0.264172 if fr_lph is not None else None

    proto_title = "SAE J1939 (Indmar Raptor)" if agg.protocol == "j1939" else "NMEA 2000"
    shallow_tag = " [SHALLOW ALERT!]" if (d_ft is not None and d_ft < 5.0) else ""
    lines = [
        f"=== 2019 Moomba Craz {proto_title} Watcher | {source_label} | {tcp_info} ===",
    ]
    if agg.protocol == "j1939":
        lines.append(
            f"Engine: {_fmt_val(snap.get('rpm'), 'd', ' RPM')}"
            f"  | Load: {_fmt_val(snap.get('eld'), 'd', '%')}"
            f"  | Torque: {_fmt_val(snap.get('trq'), 'd', '%')}"
            f"  | Throttle: {_fmt_val(snap.get('thr'), '.1f', '%')}"
            f"  | Fuel Rate: {_fmt_val(fr_gph, '.1f', ' gph')} ({_fmt_val(fr_lph, '.1f', ' L/h')})"
        )
        lines.append(
            f"Coolant: {_fmt_val(et_f, '.0f', '°F')} ({_fmt_val(et_c, '.1f', '°C')})"
            f"  | Oil: {_fmt_val(op_psi, '.0f', ' psi')} ({_fmt_val(op_kpa, 'd', ' kPa')})"
            f"  | Batt: {_fmt_val(snap.get('bv'), '.2f', ' V')}"
            f"  | Hrs: {_fmt_val(snap.get('eh'), '.1f', 'h')}"
        )
        if agg.active_dtcs:
            dtc_summary = " | ".join(
                f"SPN {d['spn']} FMI {d['fmi']} ({describe_dtc(d['spn'], d['fmi'])})"
                for d in agg.active_dtcs
            )
            lines.append(f"ACTIVE DTCs: {dtc_summary}")
        else:
            lines.append("ACTIVE DTCs: None (OK)")
    else:
        lines.append(
            f"Depth: {_fmt_val(d_ft, '.1f', ' ft')} ({_fmt_val(d_m, '.2f', ' m')}){shallow_tag}"
            f"  | Water: {_fmt_val(wt_f, '.1f', '°F')} ({_fmt_val(wt_c, '.1f', '°C')})"
            f"  | STW: {_fmt_val(stw_mph, '.1f', ' mph')}  | SOG: {_fmt_val(sog_mph, '.1f', ' mph')}"
        )
        lines.append(
            f"Engine: {_fmt_val(snap.get('rpm'), 'd', ' RPM')}"
            f"  | Coolant: {_fmt_val(et_f, '.0f', '°F')} ({_fmt_val(et_c, '.1f', '°C')})"
            f"  | Oil: {_fmt_val(op_psi, '.0f', ' psi')} ({_fmt_val(op_kpa, 'd', ' kPa')})"
            f"  | Batt: {_fmt_val(snap.get('bv'), '.2f', ' V')}"
            f"  | Hrs: {_fmt_val(snap.get('eh'), '.1f', 'h')}"
        )
        lines.append(
            f"Attitude: Heel {_fmt_val(snap.get('rol'), '+.1f', '°')}  Pitch {_fmt_val(snap.get('pit'), '+.1f', '°')}"
            f"  | Fuel: {_fmt_val(snap.get('fl'), '.1f', '%')}"
            f"  | Ballast P/S/C: {_fmt_val(snap.get('bp'), 'd', '%')}/{_fmt_val(snap.get('bs'), 'd', '%')}/{_fmt_val(snap.get('bc'), 'd', '%')}"
            f"  | Tabs P/S: {_fmt_val(snap.get('tp'), 'd', '%')}/{_fmt_val(snap.get('tsb'), 'd', '%')}"
        )

    lines.extend([
        f"Bus: {snap['pgns']} unique PGNs | {snap['fps']} fps | Warnings: 0x{snap.get('engw', 0):04x}",
        "-" * 96,
        f"{'PGN':>6} {'SRC':>3} {'ST':>3} {'HZ':>5} {'CNT':>5}  {'DATA (* = changed byte)':<26}  NAME",
    ])
    entries = agg.tracker.sorted_entries(only_unknown=only_unknown, filter_pgns=filter_pgns)
    for e in entries[:18]:
        tag = "OK" if e.known else "UNK"
        lines.append(
            f"{e.pgn:>6} {e.src:>3} {tag:>3} {e.hz:>5.1f} {e.count:>5}  "
            f"{_fmt_bytes_with_diff(e):<26}  {e.name}"
        )
    if plain:
        return "\n".join(lines) + "\n"
    return "\033[2J\033[H" + "\n".join(lines) + "\n"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="2019 Moomba Craz NMEA 2000 & SAE J1939 Bus Watcher")
    parser.add_argument("--protocol", choices=("n2k", "j1939"), default="n2k", help="CAN bus protocol (default: n2k)")
    parser.add_argument("--source", choices=("sim", "socketcan", "replay"), default="sim")
    parser.add_argument("--scenario", choices=("cycle", "surf", "cruise", "shallow", "fault"), default="cycle")
    parser.add_argument("--interface", default="can0", help="SocketCAN interface (default: can0)")
    parser.add_argument("--replay-file", help="Path to JSONL file captured with --log")
    parser.add_argument("--tcp-port", type=int, default=2000, help="TCP JSON bridge port (0 disables)")
    parser.add_argument("--tcp-host", default="0.0.0.0", help="TCP bind host (default: 0.0.0.0)")
    parser.add_argument("--log", help="Append raw CAN frames to a JSONL file")
    parser.add_argument("--only-unknown", action="store_true", help="Show only unknown/proprietary PGNs")
    parser.add_argument("--filter-pgn", help="Comma-separated PGN allowlist (e.g., 128267,127488)")
    parser.add_argument("--duration", type=float, default=0.0, help="Stop after N seconds (0 = run forever)")
    parser.add_argument("--plain", action="store_true", help="Plain text output (no ANSI clear codes)")
    parser.add_argument("--json-out", action="store_true", help="Print telemetry JSON lines instead of dashboard")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    filter_pgns: set[int] | None = None
    if args.filter_pgn:
        filter_pgns = {int(tok.strip()) for tok in args.filter_pgn.split(",") if tok.strip()}

    sniff_mode = {"mode": "unknown" if args.only_unknown else "on"}
    agg = TelemetryAggregator(protocol=args.protocol)

    def handle_cmd(cmd: str) -> None:
        if cmd == "sniff:on":
            sniff_mode["mode"] = "on"
        elif cmd == "sniff:off":
            sniff_mode["mode"] = "off"
        elif cmd == "sniff:unknown":
            sniff_mode["mode"] = "unknown"
        elif cmd == "reset":
            agg.reset()

    tcp: TcpBridgeServer | None = None
    if args.tcp_port > 0:
        tcp = TcpBridgeServer(host=args.tcp_host, port=args.tcp_port, on_command=handle_cmd)
        tcp.start()

    logger = JsonlLogger(args.log) if args.log else None
    start = time.monotonic()
    last_emit = 0.0
    last_render = 0.0

    def emit_update(entry: PgnEntry | None) -> None:
        nonlocal last_emit, last_render
        now = time.monotonic()
        if tcp is not None and entry is not None and sniff_mode["mode"] != "off":
            if sniff_mode["mode"] == "on" or not entry.known:
                tcp.broadcast("pgn", entry.to_sniffer_dict())
        if now - last_emit >= 0.5:
            snap = agg.build_snapshot(now)
            if tcp is not None:
                tcp.broadcast("telemetry", snap)
            if args.json_out:
                print(json.dumps({"type": "telemetry", "data": snap}, separators=(",", ":")), flush=True)
            last_emit = now
        if not args.json_out and now - last_render >= 0.5:
            tcp_info = f"TCP :{tcp.bound_port} ({tcp.client_count} clients)" if tcp else "TCP off"
            label = f"{args.source}:{args.scenario}" if args.source == "sim" else args.source
            print(render_dashboard(agg, label, tcp_info, args.only_unknown, filter_pgns, args.plain), end="", flush=True)
            last_render = now

    try:
        if args.source == "sim":
            if args.protocol == "j1939":
                sim: MoombaCrazSimulator | IndmarJ1939Simulator = IndmarJ1939Simulator(
                    scenario=args.scenario, start_time=start
                )
            else:
                n2k_scenario = "surf" if args.scenario == "fault" else args.scenario
                sim = MoombaCrazSimulator(scenario=n2k_scenario, start_time=start)
            while True:
                now = time.monotonic()
                if args.duration > 0 and now - start >= args.duration:
                    break
                for frame in sim.next_burst(now):
                    if logger is not None:
                        logger.write(frame)
                    res = agg.process_frame(frame)
                    if res is not None:
                        if tcp is not None and sniff_mode["mode"] != "off":
                            if sniff_mode["mode"] == "on" or not res[0].known:
                                tcp.broadcast("pgn", res[0].to_sniffer_dict())
                emit_update(None)
                time.sleep(0.2)

        elif args.source == "replay":
            if not args.replay_file:
                print("ERROR: --replay-file is required when --source replay", file=sys.stderr)
                return 2
            frames = list(replay_jsonl(args.replay_file))
            if not frames:
                print("Replay file contained 0 frames.", file=sys.stderr)
                return 1
            for frame in frames:
                res = agg.process_frame(frame)
                if res is not None and tcp is not None and sniff_mode["mode"] != "off":
                    if sniff_mode["mode"] == "on" or not res[0].known:
                        tcp.broadcast("pgn", res[0].to_sniffer_dict())
            snap = agg.build_snapshot()
            if tcp is not None:
                tcp.broadcast("telemetry", snap)
            if args.json_out:
                print(json.dumps({"type": "telemetry", "data": snap}, separators=(",", ":")), flush=True)
            else:
                tcp_info = f"TCP :{tcp.bound_port}" if tcp else "TCP off"
                print(
                    render_dashboard(
                        agg,
                        f"replay:{Path(args.replay_file).name} ({len(frames)} frames)",
                        tcp_info,
                        args.only_unknown,
                        filter_pgns,
                        plain=True,
                    ),
                    end="",
                    flush=True,
                )

        elif args.source == "socketcan":
            reader = SocketCanReader(interface=args.interface)
            reader.open()
            try:
                while True:
                    now = time.monotonic()
                    if args.duration > 0 and now - start >= args.duration:
                        break
                    frame = reader.read_frame()
                    entry: PgnEntry | None = None
                    if frame is not None:
                        if logger is not None:
                            logger.write(frame)
                        res = agg.process_frame(frame)
                        if res is not None:
                            entry = res[0]
                    emit_update(entry)
            finally:
                reader.close()

    except KeyboardInterrupt:
        pass
    finally:
        if logger is not None:
            logger.close()
        if tcp is not None:
            tcp.stop()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
