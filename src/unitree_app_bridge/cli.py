"""CLI for unitree-app-bridge-sdk (live HTTP/WS bridge server + offline state/session audit CLI)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from .replay_diag import audit_bridge_session
from .server import main as serve_main
from .state_bridge import STATE_SCHEMA, StateBridge, parse_state_frame
from .task_orchestrator import CMD_SCHEMA, TaskOrchestrator


def main(argv: Optional[List[str]] = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    if raw_argv and raw_argv[0] == "serve":
        return serve_main(raw_argv[1:])

    parser = argparse.ArgumentParser(description="Unitree App/DDS bridge server & offline session audit CLI.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("serve", help="Start the local HTTP + SSE + WebSocket robot bridge server (same as `unitree-bridge`).")

    p_st = sub.add_parser("validate-state", help="Validate a single normalized robot state JSON file.")
    p_st.add_argument("--state", type=Path, required=True)

    p_au = sub.add_parser("audit-session", help="Replay and audit an offline App/DDS bridge session JSON.")
    p_au.add_argument("--session", type=Path, required=True)
    p_au.add_argument("--read-only", action="store_true")
    p_au.add_argument("--strict", action="store_true", help="Exit 1 if any telemetry/command fault is found")

    sub.add_parser("simulate-bridge", help="Run a deterministic in-memory state + command + E-stop simulation.")

    args = parser.parse_args(raw_argv)
    try:
        if args.cmd == "validate-state":
            doc = json.loads(args.state.read_text(encoding="utf-8"))
            frame = parse_state_frame(doc)
            print(json.dumps({"schema": "guma_app_bridge_cli/1.0.0", "passed": True, "state": frame.to_dict()}, indent=2))
            return 0

        if args.cmd == "simulate-bridge":
            bridge = StateBridge()
            orch = TaskOrchestrator(bridge)
            bridge.ingest({
                "schema": STATE_SCHEMA,
                "robot_profile": "g1_29dof",
                "seq": 1,
                "timestamp_ms": 1000.0,
                "mode": "stand",
                "battery_soc_pct": 82.5,
                "max_motor_temp_c": 41.0,
                "torso_grav_z": -0.98,
                "estop_active": False,
                "fault_codes": [],
            })
            r_nav = orch.dispatch({"schema": CMD_SCHEMA, "action": "navigate_waypoint", "params": {"waypoint_id": "WP_STAGE_A", "max_vx_mps": 0.6}}, now_ms=1050.0)
            r_stop = orch.dispatch({"schema": CMD_SCHEMA, "action": "emergency_stop"}, now_ms=1080.0)
            ok = r_nav["accepted"] and r_stop["estop_latched"]
            print(json.dumps({"passed": ok, "nav_step": r_nav, "estop_step": r_stop}, indent=2))
            return 0 if ok else 1

        doc = json.loads(args.session.read_text(encoding="utf-8"))
        rep = audit_bridge_session(doc, read_only_mode=args.read_only)
    except (ValueError, OverflowError, KeyError, json.JSONDecodeError, OSError) as exc:
        print(json.dumps({"schema": "guma_app_bridge_cli/1.0.0", "passed": False, "error": str(exc)}, indent=2))
        return 1

    print(json.dumps(rep, indent=2))
    if args.strict and not rep["passed"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
