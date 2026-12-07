"""Safety-gated task command orchestrator with unconditional E-stop & damping bypass."""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

from .state_bridge import StateBridge, is_finite_real

CMD_SCHEMA = "guma_unitree_app_cmd/1.0"
STOP_ACTIONS: Tuple[str, ...] = ("emergency_stop", "damping_stop")
MOTION_ACTIONS: Tuple[str, ...] = ("set_mode", "navigate_waypoint", "run_preset_motion")
ALLOWED_ACTIONS: Tuple[str, ...] = ("query_state",) + STOP_ACTIONS + MOTION_ACTIONS


class TaskOrchestrator:
    """Routes companion-app task commands through fail-closed safety interlocks."""

    def __init__(
        self,
        bridge: StateBridge,
        read_only_mode: bool = False,
        min_battery_pct: float = 15.0,
        max_vx_mps: float = 1.0,
        max_vy_mps: float = 0.5,
        max_vyaw_rps: float = 1.0,
    ) -> None:
        if not isinstance(read_only_mode, bool):
            raise ValueError("read_only_mode must be a strict boolean")
        if not is_finite_real(min_battery_pct) or not (0.0 <= float(min_battery_pct) <= 100.0):
            raise ValueError("min_battery_pct must be finite in [0.0, 100.0]")
        for lname, lval in (("max_vx_mps", max_vx_mps), ("max_vy_mps", max_vy_mps), ("max_vyaw_rps", max_vyaw_rps)):
            if not is_finite_real(lval) or float(lval) <= 0.0:
                raise ValueError(f"{lname} must be finite and positive, got {lval!r}")
        self.bridge = bridge
        self.read_only_mode = read_only_mode
        self.min_battery_pct = float(min_battery_pct)
        self.max_vx_mps = float(max_vx_mps)
        self.max_vy_mps = float(max_vy_mps)
        self.max_vyaw_rps = float(max_vyaw_rps)
        self.estop_latched = False
        self.audit_log: List[Dict[str, Any]] = []

    def clear_estop(self, operator_confirmed: bool, fault_cleared: bool) -> bool:
        if operator_confirmed is True and fault_cleared is True:
            self.estop_latched = False
            self.bridge.clear_fault_trust(operator_confirmed=True, fault_cleared=True)
            return True
        return False

    def dispatch(self, cmd: Any, now_ms: float) -> Dict[str, Any]:
        if not isinstance(cmd, dict):
            return self._record({"accepted": False, "status": "REJECTED_INVALID_COMMAND", "estop_latched": self.estop_latched, "reason": "Command must be a JSON object"})

        action = cmd.get("action")
        # Unconditional reverse/stop actions bypass EVERY precondition (including NaN/Inf timestamps)
        if isinstance(action, str) and action in STOP_ACTIONS:
            if action == "emergency_stop":
                self.estop_latched = True
            return self._record({
                "action": action,
                "accepted": True,
                "status": "ESTOP_LATCHED" if action == "emergency_stop" else "DAMPING_STOP_EXECUTED",
                "estop_latched": self.estop_latched,
                "now_ms": float(now_ms) if is_finite_real(now_ms) else None,
            })

        if cmd.get("schema") != CMD_SCHEMA:
            return self._record({"action": action, "accepted": False, "status": "REJECTED_SCHEMA", "estop_latched": self.estop_latched, "reason": f"Unsupported command schema {cmd.get('schema')!r}"})

        if not isinstance(action, str) or action not in ALLOWED_ACTIONS:
            return self._record({"action": action, "accepted": False, "status": "REJECTED_UNKNOWN_ACTION", "estop_latched": self.estop_latched, "reason": f"Unsupported action {action!r}"})

        if not is_finite_real(now_ms) or float(now_ms) < 0.0:
            return self._record({"action": action, "accepted": False, "status": "REJECTED_BAD_TIMESTAMP", "estop_latched": self.estop_latched, "reason": f"Non-finite or negative now_ms={now_ms!r}"})

        if action == "query_state":
            snap = self.bridge.latest.to_dict() if self.bridge.latest is not None else None
            return self._record({"action": action, "accepted": True, "status": "STATE_SNAPSHOT_OK", "estop_latched": self.estop_latched, "state": snap})

        # Motion actions require clean safety interlocks
        if self.estop_latched or self.bridge.estop_observed:
            self.estop_latched = True
            return self._record({"action": action, "accepted": False, "status": "BLOCKED_ESTOP_LATCHED", "estop_latched": True, "reason": "E-stop latched or observed in telemetry"})
        if self.bridge.trust_broken:
            return self._record({"action": action, "accepted": False, "status": "BLOCKED_UNTRUSTED_STATE", "estop_latched": False, "reason": f"Bridge state untrusted after rejected telemetry: {self.bridge.last_ingest_error}"})
        if self.read_only_mode:
            return self._record({"action": action, "accepted": False, "status": "BLOCKED_READ_ONLY", "estop_latched": False, "reason": "read_only_mode enabled"})
        if self.bridge.latest is None or self.bridge.is_stale(float(now_ms)):
            return self._record({"action": action, "accepted": False, "status": "BLOCKED_STALE_STATE", "estop_latched": False, "reason": "Missing or stale robot telemetry"})
        if self.bridge.latest.estop_active or self.bridge.latest.mode == "estop" or self.bridge.latest.fault_codes:
            return self._record({"action": action, "accepted": False, "status": "BLOCKED_ROBOT_FAULT", "estop_latched": False, "reason": "Active robot estop or fault_codes"})
        if self.bridge.latest.battery_soc_pct < self.min_battery_pct:
            return self._record({"action": action, "accepted": False, "status": "BLOCKED_LOW_BATTERY", "estop_latched": False, "reason": f"Battery {self.bridge.latest.battery_soc_pct:.1f}% < {self.min_battery_pct:.1f}%"})
        if self.bridge.latest.max_motor_temp_c >= self.bridge.max_temp_c:
            return self._record({"action": action, "accepted": False, "status": "BLOCKED_OVER_TEMP", "estop_latched": False, "reason": f"Motor temp {self.bridge.latest.max_motor_temp_c:.1f} C >= {self.bridge.max_temp_c:.1f} C"})

        params = cmd.get("params", {})
        if not isinstance(params, dict):
            return self._record({"action": action, "accepted": False, "status": "REJECTED_BAD_PARAMS", "estop_latched": False, "reason": "params must be a JSON object"})

        if action == "navigate_waypoint":
            wp_id = params.get("waypoint_id")
            vx = params.get("max_vx_mps", 0.5)
            vy = params.get("max_vy_mps", 0.0)
            vyaw = params.get("max_vyaw_rps", 0.0)
            if not isinstance(wp_id, str) or not wp_id.strip():
                return self._record({"action": action, "accepted": False, "status": "REJECTED_BAD_PARAMS", "estop_latched": False, "reason": "navigate_waypoint requires non-empty string waypoint_id"})
            if not is_finite_real(vx) or float(vx) <= 0.0 or float(vx) > self.max_vx_mps:
                return self._record({"action": action, "accepted": False, "status": "REJECTED_SPEED_LIMIT", "estop_latched": False, "reason": f"max_vx_mps={vx!r} outside (0, {self.max_vx_mps}]"})
            if not is_finite_real(vy) or float(vy) < 0.0 or float(vy) > self.max_vy_mps:
                return self._record({"action": action, "accepted": False, "status": "REJECTED_SPEED_LIMIT", "estop_latched": False, "reason": f"max_vy_mps={vy!r} outside [0, {self.max_vy_mps}]"})
            if not is_finite_real(vyaw) or float(vyaw) < 0.0 or float(vyaw) > self.max_vyaw_rps:
                return self._record({"action": action, "accepted": False, "status": "REJECTED_SPEED_LIMIT", "estop_latched": False, "reason": f"max_vyaw_rps={vyaw!r} outside [0, {self.max_vyaw_rps}]"})
        elif action == "set_mode":
            target_mode = params.get("target_mode")
            if target_mode not in ("idle", "stand", "walk"):
                return self._record({"action": action, "accepted": False, "status": "REJECTED_BAD_PARAMS", "estop_latched": False, "reason": f"Invalid set_mode target_mode={target_mode!r}"})
        elif action == "run_preset_motion":
            clip_id = params.get("clip_id")
            scale = params.get("speed_scale", 1.0)
            if not isinstance(clip_id, str) or not clip_id.strip():
                return self._record({"action": action, "accepted": False, "status": "REJECTED_BAD_PARAMS", "estop_latched": False, "reason": "run_preset_motion requires non-empty string clip_id"})
            if not is_finite_real(scale) or not (0.5 <= float(scale) <= 1.25):
                return self._record({"action": action, "accepted": False, "status": "REJECTED_SPEED_LIMIT", "estop_latched": False, "reason": f"speed_scale={scale!r} outside [0.5, 1.25]"})

        return self._record({
            "action": action,
            "accepted": True,
            "status": "DISPATCHED_SIMULATED",
            "estop_latched": False,
            "now_ms": float(now_ms),
            "params": dict(params),
        })

    def _record(self, rec: Dict[str, Any]) -> Dict[str, Any]:
        self.audit_log.append(rec)
        return rec
