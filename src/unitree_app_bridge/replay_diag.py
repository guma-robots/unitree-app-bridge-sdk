"""Offline Unitree App/DDS bridge session log replayer and diagnostic auditor."""

from __future__ import annotations

from typing import Any, Dict, List

from .state_bridge import StateBridge, is_finite_real
from .task_orchestrator import TaskOrchestrator

SESSION_SCHEMA = "guma_unitree_app_session/1.0"


def audit_bridge_session(
    doc: Any,
    max_stale_ms: float = 500.0,
    max_temp_c: float = 75.0,
    read_only_mode: bool = False,
) -> Dict[str, Any]:
    """Replay and audit a serialized App/DDS bridge session JSON fail-closed."""
    faults: List[Dict[str, Any]] = []
    if not isinstance(doc, dict):
        return {"schema": "guma_app_bridge_audit/1.0.0", "passed": False, "fault_count": 1, "faults": [{"index": 0, "code": "INVALID_ROOT", "detail": "Session root must be a JSON object"}]}

    if doc.get("schema") != SESSION_SCHEMA:
        faults.append({"index": 0, "code": "UNSUPPORTED_SCHEMA", "detail": f"Unsupported session schema {doc.get('schema')!r}"})

    session_id = doc.get("session_id")
    if not isinstance(session_id, str) or not session_id.strip():
        faults.append({"index": 0, "code": "MISSING_SESSION_ID", "detail": "Missing or empty string session_id"})

    events = doc.get("events")
    if not isinstance(events, list) or not events:
        faults.append({"index": 0, "code": "EMPTY_EVENTS", "detail": "'events' must be a non-empty list"})
        return {"schema": "guma_app_bridge_audit/1.0.0", "session_id": session_id, "passed": False, "state_frames": 0, "command_events": 0, "fault_count": len(faults), "faults": faults}

    bridge = StateBridge(max_stale_ms=max_stale_ms, max_temp_c=max_temp_c)
    orch = TaskOrchestrator(bridge=bridge, read_only_mode=read_only_mode)

    state_frames = 0
    command_events = 0
    accepted_commands = 0

    for idx, ev in enumerate(events):
        if not isinstance(ev, dict):
            faults.append({"index": idx, "code": "MALFORMED_EVENT", "detail": "Event entry must be a JSON object"})
            continue
        kind = ev.get("kind")
        if kind == "state":
            try:
                res = bridge.ingest(ev.get("payload"))
                state_frames += 1
                for w in res["warnings"]:
                    faults.append({"index": idx, "code": "TELEMETRY_WARNING", "detail": w})
            except ValueError as exc:
                faults.append({"index": idx, "code": "INVALID_STATE_FRAME", "detail": str(exc)})
        elif kind == "command":
            command_events += 1
            now_ms = ev.get("now_ms")
            if not is_finite_real(now_ms):
                # Pass directly to dispatch: unconditional stop actions still latch; motion commands fail closed
                res = orch.dispatch(ev.get("payload"), now_ms=now_ms)  # type: ignore[arg-type]
            else:
                res = orch.dispatch(ev.get("payload"), now_ms=float(now_ms))
            if res["accepted"]:
                accepted_commands += 1
            else:
                faults.append({"index": idx, "code": res["status"], "detail": res.get("reason", "command rejected")})
        else:
            faults.append({"index": idx, "code": "UNKNOWN_EVENT_KIND", "detail": f"Unsupported event kind {kind!r}"})

    if state_frames == 0:
        faults.append({"index": 0, "code": "NO_STATE_TELEMETRY", "detail": "Session contained zero valid robot state telemetry frames"})

    return {
        "schema": "guma_app_bridge_audit/1.0.0",
        "session_id": session_id,
        "passed": len(faults) == 0,
        "state_frames": state_frames,
        "command_events": command_events,
        "accepted_commands": accepted_commands,
        "estop_latched": orch.estop_latched,
        "fault_count": len(faults),
        "faults": faults,
    }
