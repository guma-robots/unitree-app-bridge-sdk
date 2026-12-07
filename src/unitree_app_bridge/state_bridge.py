"""Normalized Unitree App/DDS robot state envelope and fail-closed telemetry bridge."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

STATE_SCHEMA = "guma_unitree_app_state/1.0"
SUPPORTED_ROBOT_PROFILES: Dict[str, int] = {
    "g1_29dof": 29,
    "h2x_31dof": 31,
    "go2_12dof": 12,
    "b2_12dof": 12,
    "as2_12dof": 12,
}
ALLOWED_MODES: Tuple[str, ...] = ("idle", "stand", "walk", "damping", "estop")


def is_finite_real(val: Any) -> bool:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return False
    try:
        return math.isfinite(float(val))
    except (OverflowError, ValueError, TypeError):
        return False


def _require_non_neg_int(val: Any, name: str) -> int:
    if isinstance(val, bool) or not isinstance(val, int) or val < 0:
        raise ValueError(f"{name} must be a non-negative integer, got {val!r}")
    return val


@dataclass(frozen=True)
class RobotStateFrame:
    robot_profile: str
    seq: int
    timestamp_ms: float
    mode: str
    battery_soc_pct: float
    max_motor_temp_c: float
    torso_grav_z: float
    estop_active: bool
    fault_codes: Tuple[str, ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema": STATE_SCHEMA,
            "robot_profile": self.robot_profile,
            "seq": self.seq,
            "timestamp_ms": self.timestamp_ms,
            "mode": self.mode,
            "battery_soc_pct": self.battery_soc_pct,
            "max_motor_temp_c": self.max_motor_temp_c,
            "torso_grav_z": self.torso_grav_z,
            "estop_active": self.estop_active,
            "fault_codes": list(self.fault_codes),
        }


def parse_state_frame(raw: Any) -> RobotStateFrame:
    """Parse and validate a serialized App/DDS robot state JSON object fail-closed."""
    if not isinstance(raw, dict):
        raise ValueError("State frame must be a JSON object")
    if raw.get("schema") != STATE_SCHEMA:
        raise ValueError(f"Unsupported state schema {raw.get('schema')!r}; expected {STATE_SCHEMA!r}")

    profile = raw.get("robot_profile")
    if not isinstance(profile, str) or profile not in SUPPORTED_ROBOT_PROFILES:
        raise ValueError(f"Unsupported robot_profile {profile!r}; expected one of {sorted(SUPPORTED_ROBOT_PROFILES)}")

    seq = _require_non_neg_int(raw.get("seq"), "seq")

    ts = raw.get("timestamp_ms")
    if not is_finite_real(ts) or float(ts) < 0.0:
        raise ValueError(f"timestamp_ms must be finite >= 0.0, got {ts!r}")

    mode = raw.get("mode")
    if not isinstance(mode, str) or mode not in ALLOWED_MODES:
        raise ValueError(f"Unsupported mode {mode!r}; expected one of {ALLOWED_MODES}")

    soc = raw.get("battery_soc_pct")
    if not is_finite_real(soc) or not (0.0 <= float(soc) <= 100.0):
        raise ValueError(f"battery_soc_pct must be finite in [0.0, 100.0], got {soc!r}")

    temp = raw.get("max_motor_temp_c")
    if not is_finite_real(temp) or not (-20.0 <= float(temp) <= 120.0):
        raise ValueError(f"max_motor_temp_c must be finite in [-20.0, 120.0], got {temp!r}")

    grav_z = raw.get("torso_grav_z")
    if not is_finite_real(grav_z) or not (-1.0 <= float(grav_z) <= 1.0):
        raise ValueError(f"torso_grav_z must be finite in [-1.0, 1.0], got {grav_z!r}")

    estop = raw.get("estop_active")
    if not isinstance(estop, bool):
        raise ValueError(f"estop_active must be a strict boolean, got {type(estop).__name__}")
    if mode == "estop" and not estop:
        raise ValueError("Contradictory state: mode='estop' requires estop_active=True")

    faults_raw = raw.get("fault_codes", [])
    if not isinstance(faults_raw, list) or not all(isinstance(x, str) and x.strip() for x in faults_raw):
        raise ValueError("fault_codes must be a list of non-empty strings")

    return RobotStateFrame(
        robot_profile=profile,
        seq=seq,
        timestamp_ms=float(ts),
        mode=mode,
        battery_soc_pct=float(soc),
        max_motor_temp_c=float(temp),
        torso_grav_z=float(grav_z),
        estop_active=estop,
        fault_codes=tuple(faults_raw),
    )


class StateBridge:
    """Tracks normalized companion-app/DDS telemetry state with monotonic & staleness guards."""

    def __init__(self, max_stale_ms: float = 500.0, max_temp_c: float = 75.0) -> None:
        if not is_finite_real(max_stale_ms) or float(max_stale_ms) <= 0.0:
            raise ValueError("max_stale_ms must be finite and positive")
        if not is_finite_real(max_temp_c) or float(max_temp_c) <= 0.0:
            raise ValueError("max_temp_c must be finite and positive")
        self.max_stale_ms = float(max_stale_ms)
        self.max_temp_c = float(max_temp_c)
        self.latest: Optional[RobotStateFrame] = None
        self.frame_count = 0
        self.trust_broken = False
        self.estop_observed = False
        self.last_ingest_error: Optional[str] = None

    def clear_fault_trust(self, operator_confirmed: bool, fault_cleared: bool) -> bool:
        if operator_confirmed is True and fault_cleared is True:
            self.trust_broken = False
            self.estop_observed = False
            self.last_ingest_error = None
            return True
        return False

    def ingest(self, raw: Any) -> Dict[str, Any]:
        if isinstance(raw, dict) and (raw.get("mode") == "estop" or raw.get("estop_active") is True):
            self.estop_observed = True
        try:
            frame = parse_state_frame(raw)
            warnings: List[str] = []
            if self.latest is not None:
                if frame.robot_profile != self.latest.robot_profile:
                    raise ValueError(f"Robot profile mismatch ({frame.robot_profile!r} != {self.latest.robot_profile!r})")
                if frame.timestamp_ms < self.latest.timestamp_ms:
                    raise ValueError(f"Non-monotonic state timestamp {frame.timestamp_ms} < {self.latest.timestamp_ms}")
                gap = frame.timestamp_ms - self.latest.timestamp_ms
                if gap > self.max_stale_ms:
                    warnings.append(f"telemetry_gap_ms={gap:.1f} exceeded {self.max_stale_ms:.1f}")
        except ValueError as exc:
            self.trust_broken = True
            self.last_ingest_error = str(exc)
            raise
        if frame.max_motor_temp_c >= self.max_temp_c:
            warnings.append(f"over_temp_c={frame.max_motor_temp_c:.1f}")
        if frame.estop_active or frame.mode == "estop":
            self.estop_observed = True
        elif not self.estop_observed and not frame.fault_codes:
            self.trust_broken = False
            self.last_ingest_error = None
        self.latest = frame
        self.frame_count += 1
        return {"ingested": True, "seq": frame.seq, "mode": frame.mode, "warnings": warnings}

    def is_stale(self, now_ms: float) -> bool:
        if self.latest is None or not is_finite_real(now_ms):
            return True
        age = float(now_ms) - self.latest.timestamp_ms
        return age < -1000.0 or age > self.max_stale_ms
