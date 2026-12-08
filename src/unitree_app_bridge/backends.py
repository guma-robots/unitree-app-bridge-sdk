"""Pluggable robot backends for unitree-bridge: 50 Hz 2D physics simulator and model-specific unitree_sdk2_python adapters."""

from __future__ import annotations

import collections
import math
import re
import threading
import time
from dataclasses import dataclass
from typing import Any, Deque, Dict, List, Optional, Tuple

from .state_bridge import STATE_SCHEMA, StateBridge, is_finite_real

SAFETY_SCALE_DEFAULT = 0.90
IFACE_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
SDK2_VERIFIED_ROBOTS: Tuple[str, ...] = ("g1", "go2", "b2")


@dataclass(frozen=True)
class RobotSpec:
    robot: str
    profile: str
    kind: str  # "humanoid" | "quadruped"
    dof: int
    nominal_max_vx: float
    nominal_max_vy: float
    nominal_max_vyaw: float
    accel_lin_mps2: float
    accel_yaw_rps2: float
    max_temp_c: float = 75.0
    min_battery_pct: float = 15.0


# Conservative synthetic velocity envelopes — verify against official Unitree SKU datasheet before real hardware runs
ROBOT_SPECS: Dict[str, RobotSpec] = {
    "g1": RobotSpec("g1", "g1_29dof", "humanoid", 29, 1.0, 0.5, 1.2, 2.2, 3.0),
    "h2x": RobotSpec("h2x", "h2x_31dof", "humanoid", 31, 0.8, 0.4, 1.0, 1.8, 2.5),
    "go2": RobotSpec("go2", "go2_12dof", "quadruped", 12, 1.5, 0.8, 2.0, 3.5, 4.5),
    "b2": RobotSpec("b2", "b2_12dof", "quadruped", 12, 1.8, 0.8, 1.8, 3.0, 4.0),
    "as2": RobotSpec("as2", "as2_12dof", "quadruped", 12, 1.5, 0.8, 1.8, 3.0, 4.0),
}

# Process-wide guard tracking official unitree_sdk2py singleton ChannelFactoryInitialize(domain, iface)
_SDK2_FACTORY_LOCK = threading.Lock()
_SDK2_FACTORY_BINDING: Optional[Tuple[int, str]] = None


def _clamp_sym(val: float, cap: float) -> Tuple[float, bool]:
    if val > cap:
        return cap, True
    if val < -cap:
        return -cap, True
    return (0.0 if val == 0.0 else val), False


def _validate_velocity_component(val: Any, name: str) -> float:
    if not is_finite_real(val):
        raise ValueError(f"Parameter '{name}' must be a finite number, got {val!r}")
    f = float(val)
    if abs(f) > 100.0:
        raise ValueError(f"Parameter '{name}'={f} exceeds hard sanity envelope [-100, 100]")
    return 0.0 if f == 0.0 else f


class RobotBackend:
    """Common thread-safe interface implemented by SimPhysicsBackend and UnitreeSDK2Backend."""

    backend_name: str = "base"

    def __init__(
        self,
        *,
        robot: str = "g1",
        read_only: bool = False,
        watchdog_ms: float = 1000.0,
        safety_scale: float = SAFETY_SCALE_DEFAULT,
    ) -> None:
        key = robot.strip().lower()
        if key not in ROBOT_SPECS:
            raise ValueError(f"Unsupported robot '{robot}'; expected one of {sorted(ROBOT_SPECS)}")
        if not isinstance(read_only, bool):
            raise ValueError("read_only must be a strict boolean")
        if not is_finite_real(watchdog_ms) or not (100.0 <= float(watchdog_ms) <= 30000.0):
            raise ValueError("watchdog_ms must be finite in [100, 30000]")
        if not is_finite_real(safety_scale) or not (0.1 <= float(safety_scale) <= 1.0):
            raise ValueError("safety_scale must be finite in [0.1, 1.0]")

        self.spec: RobotSpec = ROBOT_SPECS[key]
        self.read_only: bool = read_only
        self.watchdog_ms: float = float(watchdog_ms)
        self.safety_scale: float = float(safety_scale)
        self.max_vx: float = round(self.spec.nominal_max_vx * self.safety_scale, 4)
        self.max_vy: float = round(self.spec.nominal_max_vy * self.safety_scale, 4)
        self.max_vyaw: float = round(self.spec.nominal_max_vyaw * self.safety_scale, 4)

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._started_mono = time.monotonic()
        self.bridge = StateBridge(max_stale_ms=max(1500.0, self.watchdog_ms * 2.0), max_temp_c=self.spec.max_temp_c)
        self.estop_latched: bool = False
        self.estop_event_id: int = 0
        self.last_cmd_mono: Optional[float] = None
        self.last_action: str = "init"
        self.commands_total: int = 0

    def start(self) -> None:
        raise NotImplementedError

    def stop(self) -> None:
        self._stop_event.set()

    def get_state(self) -> Dict[str, Any]:
        raise NotImplementedError

    def get_health(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "ok": True,
                "backend": self.backend_name,
                "robot": self.spec.robot,
                "robot_profile": self.spec.profile,
                "kind": self.spec.kind,
                "dof": self.spec.dof,
                "read_only": self.read_only,
                "estop_latched": self.estop_latched,
                "estop_event_id": self.estop_event_id,
                "watchdog_ms": self.watchdog_ms,
                "safety_scale": self.safety_scale,
                "velocity_caps": {
                    "max_vx_mps": self.max_vx,
                    "max_vy_mps": self.max_vy,
                    "max_vyaw_rps": self.max_vyaw,
                },
                "uptime_s": round(time.monotonic() - self._started_mono, 2),
            }

    def cmd_walk(self, vx: float, vy: float = 0.0, vyaw: float = 0.0) -> Dict[str, Any]:
        raise NotImplementedError

    def cmd_stand(self) -> Dict[str, Any]:
        raise NotImplementedError

    def cmd_damp(self) -> Dict[str, Any]:
        raise NotImplementedError

    def cmd_estop(self) -> Dict[str, Any]:
        raise NotImplementedError

    def cmd_clear_estop(
        self,
        *,
        operator_confirmed: bool,
        fault_cleared: bool,
        estop_event_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        raise NotImplementedError


class SimPhysicsBackend(RobotBackend):
    """Built-in 50 Hz 2D rigid-body kinematics, thermal, battery, and command-watchdog simulator."""

    backend_name = "sim"

    def __init__(
        self,
        *,
        robot: str = "g1",
        read_only: bool = False,
        watchdog_ms: float = 1000.0,
        safety_scale: float = SAFETY_SCALE_DEFAULT,
        sim_hz: float = 50.0,
    ) -> None:
        super().__init__(robot=robot, read_only=read_only, watchdog_ms=watchdog_ms, safety_scale=safety_scale)
        if not is_finite_real(sim_hz) or not (10.0 <= float(sim_hz) <= 200.0):
            raise ValueError("sim_hz must be finite in [10, 200]")
        self._sim_hz = float(sim_hz)
        self._thread: Optional[threading.Thread] = None
        self._shutting_down = False

        # Simulated physical state
        self._seq = 0
        self._mode = "stand"
        self._x = 0.0
        self._y = 0.0
        self._yaw = 0.0
        self._vx = 0.0
        self._vy = 0.0
        self._vyaw = 0.0
        self._target_vx = 0.0
        self._target_vy = 0.0
        self._target_vyaw = 0.0
        self._battery_pct = 88.5
        self._temp_c = 34.0
        self._torso_grav_z = -0.995
        self._fault_codes: List[str] = []
        self._trail: Deque[Dict[str, float]] = collections.deque(maxlen=150)
        self._trail.append({"x": 0.0, "y": 0.0, "yaw": 0.0})
        self._last_trail_mono = self._started_mono
        self._watchdog_timed_out = False
        self._publish_bridge_frame_locked()

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._shutting_down = False
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._run_loop, name=f"unitree-sim-{self.spec.robot}", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        with self._lock:
            self._shutting_down = True
            self._target_vx = self._target_vy = self._target_vyaw = 0.0
        self._stop_event.set()
        th = self._thread
        if th is not None and th.is_alive():
            th.join(timeout=2.0)

    def _run_loop(self) -> None:
        dt_target = 1.0 / self._sim_hz
        last = time.monotonic()
        while not self._stop_event.is_set():
            self._stop_event.wait(dt_target)
            now = time.monotonic()
            dt = min(0.1, max(0.001, now - last))
            last = now
            with self._lock:
                self._step_locked(dt, now)

    def _step_locked(self, dt: float, now: float) -> None:
        if self._mode == "walk" and self.last_cmd_mono is not None:
            elapsed_ms = (now - self.last_cmd_mono) * 1000.0
            if elapsed_ms > self.watchdog_ms:
                self._target_vx = 0.0
                self._target_vy = 0.0
                self._target_vyaw = 0.0
                self._watchdog_timed_out = True
                if abs(self._vx) < 0.02 and abs(self._vy) < 0.02 and abs(self._vyaw) < 0.02:
                    self._vx = self._vy = self._vyaw = 0.0
                    self._mode = "stand"

        if self._mode in ("estop", "damping", "idle"):
            decay = math.exp(-12.0 * dt)
            self._vx = 0.0 if abs(self._vx * decay) < 1e-3 else self._vx * decay
            self._vy = 0.0 if abs(self._vy * decay) < 1e-3 else self._vy * decay
            self._vyaw = 0.0 if abs(self._vyaw * decay) < 1e-3 else self._vyaw * decay
            self._target_vx = self._target_vy = self._target_vyaw = 0.0
        else:
            max_dv = self.spec.accel_lin_mps2 * dt
            max_dw = self.spec.accel_yaw_rps2 * dt
            self._vx += max(-max_dv, min(max_dv, self._target_vx - self._vx))
            self._vy += max(-max_dv, min(max_dv, self._target_vy - self._vy))
            self._vyaw += max(-max_dw, min(max_dw, self._target_vyaw - self._vyaw))

        cos_y = math.cos(self._yaw)
        sin_y = math.sin(self._yaw)
        self._x += (self._vx * cos_y - self._vy * sin_y) * dt
        self._y += (self._vx * sin_y + self._vy * cos_y) * dt
        self._yaw = math.atan2(math.sin(self._yaw + self._vyaw * dt), math.cos(self._yaw + self._vyaw * dt))

        speed = math.hypot(self._vx, self._vy) + 0.35 * abs(self._vyaw)
        ambient = 32.0
        heat_gain = 0.45 * speed * speed + (0.08 if self._mode in ("stand", "walk") else 0.0)
        cooling = 0.06 * (self._temp_c - ambient)
        self._temp_c = max(25.0, min(95.0, self._temp_c + (heat_gain - cooling) * dt))
        drain_rate = 0.002 + 0.015 * speed
        self._battery_pct = max(0.0, self._battery_pct - drain_rate * dt)

        if self._mode == "walk" and speed > 0.05:
            self._torso_grav_z = max(-1.0, min(-0.92, -0.985 + 0.01 * math.sin(now * 6.0)))
        else:
            self._torso_grav_z = -0.995

        if (now - self._last_trail_mono) >= 0.2:
            last_pt = self._trail[-1]
            if math.hypot(self._x - last_pt["x"], self._y - last_pt["y"]) >= 0.02 or abs(self._yaw - last_pt["yaw"]) >= 0.05:
                self._trail.append({"x": round(self._x, 3), "y": round(self._y, 3), "yaw": round(self._yaw, 3)})
                self._last_trail_mono = now

        self._publish_bridge_frame_locked()

    def _publish_bridge_frame_locked(self) -> None:
        self._seq += 1
        ts_ms = round((time.monotonic() - self._started_mono) * 1000.0, 2)
        self.bridge.ingest(
            {
                "schema": STATE_SCHEMA,
                "robot_profile": self.spec.profile,
                "seq": self._seq,
                "timestamp_ms": ts_ms,
                "mode": self._mode,
                "battery_soc_pct": round(self._battery_pct, 2),
                "max_motor_temp_c": round(self._temp_c, 2),
                "torso_grav_z": round(self._torso_grav_z, 4),
                "estop_active": self.estop_latched or self._mode == "estop",
                "fault_codes": list(self._fault_codes),
            }
        )

    def _check_motion_preconditions_locked(self) -> Optional[Tuple[str, str]]:
        if self._shutting_down:
            return ("BLOCKED_SHUTTING_DOWN", "Bridge backend is shutting down.")
        if self.estop_latched or self._mode == "estop":
            return ("BLOCKED_ESTOP_LATCHED", "E-stop is latched; call POST /api/v1/cmd/clear_estop first.")
        if self.read_only:
            return ("BLOCKED_READ_ONLY", "Bridge started in read-only mode; restart without --read-only to enable motion.")
        if self._fault_codes:
            return ("BLOCKED_ROBOT_FAULT", f"Active robot fault_codes: {self._fault_codes}")
        if self._battery_pct < self.spec.min_battery_pct:
            return ("BLOCKED_LOW_BATTERY", f"Battery {self._battery_pct:.1f}% < {self.spec.min_battery_pct:.1f}%")
        if self._temp_c >= self.spec.max_temp_c:
            return ("BLOCKED_OVER_TEMP", f"Motor temp {self._temp_c:.1f} C >= {self.spec.max_temp_c:.1f} C")
        return None

    def get_state(self) -> Dict[str, Any]:
        with self._lock:
            now = time.monotonic()
            wd_rem_ms: Optional[float] = None
            if self._mode == "walk" and self.last_cmd_mono is not None:
                wd_rem_ms = round(max(0.0, self.watchdog_ms - (now - self.last_cmd_mono) * 1000.0), 1)
            latest = self.bridge.latest.to_dict() if self.bridge.latest else {}
            return {
                **latest,
                "backend": self.backend_name,
                "robot": self.spec.robot,
                "read_only": self.read_only,
                "estop_latched": self.estop_latched,
                "estop_event_id": self.estop_event_id,
                "commanded_mode": self._mode,
                "observed_mode": self._mode,
                "telemetry_connected": True,
                "telemetry_age_ms": 0.0,
                "watchdog_ms": self.watchdog_ms,
                "watchdog_remaining_ms": wd_rem_ms,
                "watchdog_timed_out": self._watchdog_timed_out,
                "pose": {"x": round(self._x, 3), "y": round(self._y, 3), "yaw": round(self._yaw, 3)},
                "velocity": {"vx": round(self._vx, 3), "vy": round(self._vy, 3), "vyaw": round(self._vyaw, 3)},
                "target_velocity": {
                    "vx": round(self._target_vx, 3),
                    "vy": round(self._target_vy, 3),
                    "vyaw": round(self._target_vyaw, 3),
                },
                "velocity_caps": {
                    "max_vx_mps": self.max_vx,
                    "max_vy_mps": self.max_vy,
                    "max_vyaw_rps": self.max_vyaw,
                },
                "last_action": self.last_action,
                "commands_total": self.commands_total,
                "trail": list(self._trail),
            }

    def cmd_walk(self, vx: float, vy: float = 0.0, vyaw: float = 0.0) -> Dict[str, Any]:
        vx_f = _validate_velocity_component(vx, "vx")
        vy_f = _validate_velocity_component(vy, "vy")
        vyaw_f = _validate_velocity_component(vyaw, "vyaw")
        with self._lock:
            self.commands_total += 1
            blocked = self._check_motion_preconditions_locked()
            if blocked is not None:
                return {
                    "accepted": False,
                    "status": blocked[0],
                    "reason": blocked[1],
                    "estop_latched": self.estop_latched,
                    "estop_event_id": self.estop_event_id,
                }
            c_vx, cl1 = _clamp_sym(vx_f, self.max_vx)
            c_vy, cl2 = _clamp_sym(vy_f, self.max_vy)
            c_vyaw, cl3 = _clamp_sym(vyaw_f, self.max_vyaw)
            self._target_vx = c_vx
            self._target_vy = c_vy
            self._target_vyaw = c_vyaw
            self._mode = "walk" if (abs(c_vx) > 0.0 or abs(c_vy) > 0.0 or abs(c_vyaw) > 0.0) else "stand"
            self.last_cmd_mono = time.monotonic()
            self._watchdog_timed_out = False
            self.last_action = "walk"
            self._publish_bridge_frame_locked()
            return {
                "accepted": True,
                "status": "WALK_COMMAND_APPLIED",
                "mode": self._mode,
                "clamped": cl1 or cl2 or cl3,
                "applied_velocity": {"vx": round(c_vx, 4), "vy": round(c_vy, 4), "vyaw": round(c_vyaw, 4)},
                "estop_latched": False,
            }

    def cmd_stand(self) -> Dict[str, Any]:
        with self._lock:
            self.commands_total += 1
            blocked = self._check_motion_preconditions_locked()
            if blocked is not None:
                return {
                    "accepted": False,
                    "status": blocked[0],
                    "reason": blocked[1],
                    "estop_latched": self.estop_latched,
                    "estop_event_id": self.estop_event_id,
                }
            self._target_vx = self._target_vy = self._target_vyaw = 0.0
            self._mode = "stand"
            self._watchdog_timed_out = False
            self.last_action = "stand"
            self._publish_bridge_frame_locked()
            return {"accepted": True, "status": "STAND_ACTIVE", "mode": self._mode, "estop_latched": False}

    def cmd_damp(self) -> Dict[str, Any]:
        """Unconditional damping stop — NEVER gated by read_only, staleness, or any precondition."""
        with self._lock:
            self.commands_total += 1
            self._target_vx = self._target_vy = self._target_vyaw = 0.0
            self._vx = self._vy = self._vyaw = 0.0
            if not self.estop_latched:
                self._mode = "damping"
            self.last_action = "damp"
            self._publish_bridge_frame_locked()
            return {
                "accepted": True,
                "status": "DAMPING_STOP_EXECUTED",
                "mode": self._mode,
                "estop_latched": self.estop_latched,
                "estop_event_id": self.estop_event_id,
            }

    def cmd_estop(self) -> Dict[str, Any]:
        """Unconditional latched emergency stop — NEVER gated by read_only or any precondition."""
        with self._lock:
            self.commands_total += 1
            self._target_vx = self._target_vy = self._target_vyaw = 0.0
            self._vx = self._vy = self._vyaw = 0.0
            self.estop_latched = True
            self.estop_event_id += 1
            self._mode = "estop"
            self.last_action = "estop"
            self._publish_bridge_frame_locked()
            return {
                "accepted": True,
                "status": "ESTOP_LATCHED",
                "mode": self._mode,
                "estop_latched": True,
                "estop_event_id": self.estop_event_id,
            }

    def cmd_clear_estop(
        self,
        *,
        operator_confirmed: bool,
        fault_cleared: bool,
        estop_event_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        if operator_confirmed is not True or fault_cleared is not True:
            return {
                "accepted": False,
                "status": "REJECTED_CLEAR_PRECONDITION",
                "reason": "Both operator_confirmed=true and fault_cleared=true strict booleans are required.",
                "estop_latched": self.estop_latched,
                "estop_event_id": self.estop_event_id,
            }
        with self._lock:
            self.commands_total += 1
            if estop_event_id is not None:
                if isinstance(estop_event_id, bool) or not isinstance(estop_event_id, int) or estop_event_id != self.estop_event_id:
                    return {
                        "accepted": False,
                        "status": "REJECTED_EVENT_ID_MISMATCH",
                        "reason": f"estop_event_id={estop_event_id!r} does not match current latch event {self.estop_event_id}.",
                        "estop_latched": self.estop_latched,
                        "estop_event_id": self.estop_event_id,
                    }
            if self._temp_c >= self.spec.max_temp_c or self._battery_pct < self.spec.min_battery_pct or self._fault_codes:
                return {
                    "accepted": False,
                    "status": "BLOCKED_ACTIVE_FAULT",
                    "reason": "Cannot clear E-stop while thermal, battery, or hardware faults remain active.",
                    "estop_latched": self.estop_latched,
                    "estop_event_id": self.estop_event_id,
                }
            self.estop_latched = False
            self._mode = "idle"
            self.bridge.clear_fault_trust(operator_confirmed=True, fault_cleared=True)
            self.last_action = "clear_estop"
            self._publish_bridge_frame_locked()
            return {
                "accepted": True,
                "status": "ESTOP_CLEARED_TO_IDLE",
                "mode": self._mode,
                "estop_latched": False,
                "estop_event_id": self.estop_event_id,
            }


class UnitreeSDK2Backend(RobotBackend):
    """Model-specific unitree_sdk2_python adapter for verified Unitree models: G1, Go2, and B2.

    - G1:  rt/lowstate (unitree_hg.LowState_) + rt/lf/bmsstate (unitree_hg.BmsState_) + g1.loco.LocoClient (BalanceStand(0))
    - Go2: rt/lowstate (unitree_go.LowState_) + rt/sportmodestate (SportModeState_) + go2.sport.SportClient (BalanceStand())
    - B2:  rt/lowstate (unitree_go.LowState_) + rt/sportmodestate (SportModeState_) + b2.sport.SportClient (BalanceStand())
    """

    backend_name = "sdk2"

    def __init__(
        self,
        *,
        robot: str = "g1",
        iface: str = "eth0",
        domain_id: int = 0,
        read_only: bool = True,
        watchdog_ms: float = 1000.0,
        safety_scale: float = SAFETY_SCALE_DEFAULT,
    ) -> None:
        key = robot.strip().lower()
        if key not in SDK2_VERIFIED_ROBOTS:
            raise ValueError(
                f"--backend sdk2 currently supports verified upstream SDK2 adapters {SDK2_VERIFIED_ROBOTS}; "
                f"got '{robot}'. Use --backend sim for '{robot}'."
            )
        super().__init__(robot=key, read_only=read_only, watchdog_ms=watchdog_ms, safety_scale=safety_scale)
        if not IFACE_RE.match(iface):
            raise ValueError(f"Invalid network interface name: {iface!r}")
        if isinstance(domain_id, bool) or not isinstance(domain_id, int) or not (0 <= domain_id <= 232):
            raise ValueError(f"domain_id must be an integer in [0, 232], got {domain_id!r}")
        self.iface = iface
        self.domain_id = domain_id

        self._rpc_lock = threading.Lock()
        self._starting = False
        self._started = False
        self._shutting_down = False
        self._stop_in_progress = False
        self._stop_retry_pending = False
        self._stop_retry_count = 0

        self._client: Any = None
        self._lowstate_sub: Any = None
        self._bms_sub: Any = None
        self._sport_sub: Any = None
        self._poll_thread: Optional[threading.Thread] = None

        self._seq = 0
        self._commanded_mode = "idle"
        self._observed_mode = "unknown"
        self._battery_pct: Optional[float] = None
        self._temp_c: Optional[float] = None
        self._torso_grav_z = -1.0
        self._fault_codes: List[str] = []
        self._pose = {"x": 0.0, "y": 0.0, "yaw": 0.0}
        self._velocity = {"vx": 0.0, "vy": 0.0, "vyaw": 0.0}
        self._last_lowstate_mono: Optional[float] = None
        self._last_bms_mono: Optional[float] = None
        self._last_sport_mono: Optional[float] = None
        self._last_sdk_error: Optional[str] = None
        self._trail: Deque[Dict[str, float]] = collections.deque(maxlen=150)

    def start(self) -> None:
        global _SDK2_FACTORY_BINDING
        with self._lock:
            if self._started or self._starting:
                raise RuntimeError("UnitreeSDK2Backend is already started or starting.")
            self._starting = True
            self._shutting_down = False

        opened_subs: List[Any] = []
        try:
            try:
                from unitree_sdk2py.core.channel import ChannelFactoryInitialize, ChannelSubscriber  # type: ignore[import-not-found]
                if self.spec.robot == "g1":
                    from unitree_sdk2py.idl.unitree_hg.msg.dds_ import BmsState_, LowState_  # type: ignore[import-not-found]
                    from unitree_sdk2py.g1.loco.g1_loco_client import LocoClient  # type: ignore[import-not-found]
                    low_cls, bms_cls, sport_cls, client_cls = LowState_, BmsState_, None, LocoClient
                elif self.spec.robot == "go2":
                    from unitree_sdk2py.idl.unitree_go.msg.dds_ import LowState_, SportModeState_  # type: ignore[import-not-found]
                    from unitree_sdk2py.go2.sport.sport_client import SportClient  # type: ignore[import-not-found]
                    low_cls, bms_cls, sport_cls, client_cls = LowState_, None, SportModeState_, SportClient
                else:  # b2
                    from unitree_sdk2py.idl.unitree_go.msg.dds_ import LowState_, SportModeState_  # type: ignore[import-not-found]
                    from unitree_sdk2py.b2.sport.sport_client import SportClient  # type: ignore[import-not-found]
                    low_cls, bms_cls, sport_cls, client_cls = LowState_, None, SportModeState_, SportClient
            except Exception as exc:
                raise RuntimeError(
                    f"Optional 'unitree_sdk2py' backend failed to load ({exc.__class__.__name__}: {exc}). "
                    "Install official unitree_sdk2_python (EDU robot over Ethernet) or run with `--backend sim`."
                ) from exc

            binding = (self.domain_id, self.iface)
            with _SDK2_FACTORY_LOCK:
                if _SDK2_FACTORY_BINDING is not None and _SDK2_FACTORY_BINDING != binding:
                    raise RuntimeError(
                        f"unitree_sdk2py ChannelFactory singleton already initialized with {_SDK2_FACTORY_BINDING}; "
                        f"cannot re-bind to {binding} in the same process."
                    )
                ChannelFactoryInitialize(self.domain_id, self.iface)
                _SDK2_FACTORY_BINDING = binding

            low_sub = ChannelSubscriber("rt/lowstate", low_cls)
            low_sub.Init()
            opened_subs.append(low_sub)
            self._lowstate_sub = low_sub

            if bms_cls is not None:
                bms_sub = ChannelSubscriber("rt/lf/bmsstate", bms_cls)
                bms_sub.Init()
                opened_subs.append(bms_sub)
                self._bms_sub = bms_sub

            if sport_cls is not None:
                sport_sub = ChannelSubscriber("rt/sportmodestate", sport_cls)
                sport_sub.Init()
                opened_subs.append(sport_sub)
                self._sport_sub = sport_sub

            client = client_cls()
            if hasattr(client, "SetTimeout"):
                client.SetTimeout(0.5)
            if hasattr(client, "Init"):
                client.Init()
            self._client = client

            self._stop_event.clear()
            with self._lock:
                self._started = True
                self._starting = False
            self._poll_thread = threading.Thread(target=self._poll_loop, name=f"unitree-sdk2-{self.spec.robot}", daemon=True)
            self._poll_thread.start()
        except BaseException:
            for sub in opened_subs:
                if hasattr(sub, "Close"):
                    try:
                        sub.Close()
                    except Exception:
                        pass
            with self._lock:
                self._client = None
                self._lowstate_sub = None
                self._bms_sub = None
                self._sport_sub = None
                self._started = False
                self._starting = False
            raise

    def stop(self) -> None:
        with self._lock:
            self._shutting_down = True
        self._stop_event.set()
        # Best-effort hardware stop on shutdown before tearing down DDS subscribers
        self._invoke_hardware_stop()
        th = self._poll_thread
        if th is not None and th.is_alive():
            th.join(timeout=2.0)
        for sub in (self._lowstate_sub, self._bms_sub, self._sport_sub):
            if sub is not None and hasattr(sub, "Close"):
                try:
                    sub.Close()
                except Exception:
                    pass
        with self._lock:
            self._client = None
            self._lowstate_sub = None
            self._bms_sub = None
            self._sport_sub = None
            self._started = False

    def _call_client_rpc(
        self,
        method_name: str,
        *args: Any,
        require_motion_ok: bool = False,
    ) -> Tuple[bool, Optional[int], Optional[str]]:
        """Execute one SDK2 RPC with bounded serialization, dispatch-time safety recheck, and strict int(0) check."""
        with self._rpc_lock:
            if require_motion_ok:
                with self._lock:
                    blocked = self._check_motion_preconditions_locked()
                    if blocked is not None:
                        return False, None, f"{blocked[0]}: {blocked[1]}"
            client = self._client
            if client is None:
                return False, None, "SDK2 client is not initialized."
            fn = getattr(client, method_name, None)
            if not callable(fn):
                return False, None, f"SDK2 client missing required method '{method_name}'."
            try:
                rc = fn(*args)
            except Exception as exc:
                return False, None, f"{method_name} raised {exc.__class__.__name__}: {exc}"
            if rc is None:
                return False, None, f"{method_name} returned None (expected integer 0)."
            if isinstance(rc, bool) or not isinstance(rc, int):
                return False, None, f"{method_name} returned non-integer status {rc!r}."
            if rc != 0:
                return False, rc, f"{method_name} failed with SDK2 return code {rc}."
            return True, 0, None

    def _invoke_hardware_stop(self) -> Tuple[bool, List[str]]:
        """Invoke BOTH damp and stop-velocity RPCs independently using exact int-returning upstream SDK2 methods."""
        errs: List[str] = []
        if self.spec.robot == "g1":
            # Official G1 LocoClient: SetFsmId(1) (Damp) & SetVelocity(0,0,0,1.0) (StopMove) return integer RPC status codes
            damp_ok, _, damp_err = self._call_client_rpc("SetFsmId", 1)
            stop_ok, _, stop_err = self._call_client_rpc("SetVelocity", 0.0, 0.0, 0.0, 1.0)
        else:
            damp_ok, _, damp_err = self._call_client_rpc("Damp")
            stop_ok, _, stop_err = self._call_client_rpc("StopMove")
        if not damp_ok and damp_err:
            errs.append(damp_err)
        if not stop_ok and stop_err:
            errs.append(stop_err)
        return (damp_ok and stop_ok), errs

    def _poll_loop(self) -> None:
        while not self._stop_event.is_set():
            now = time.monotonic()
            low_msg = bms_msg = sport_msg = None
            try:
                if self._lowstate_sub is not None:
                    low_msg = self._lowstate_sub.Read(timeout=0.04)
                if self._bms_sub is not None:
                    bms_msg = self._bms_sub.Read(timeout=0.01)
                if self._sport_sub is not None:
                    sport_msg = self._sport_sub.Read(timeout=0.01)
            except Exception:
                pass

            need_wd_stop = False
            need_retry_stop = False
            with self._lock:
                if bms_msg is not None:
                    self._ingest_bms_locked(bms_msg, now)
                if low_msg is not None:
                    self._ingest_lowstate_locked(low_msg, now)
                if sport_msg is not None:
                    self._ingest_sportstate_locked(sport_msg, now)
                if self._commanded_mode == "walk" and self.last_cmd_mono is not None:
                    if (now - self.last_cmd_mono) * 1000.0 > self.watchdog_ms:
                        need_wd_stop = True
                if self._stop_retry_pending and self._stop_retry_count < 5:
                    need_retry_stop = True

            # Execute watchdog / retry RPCs outside state lock so telemetry & stop endpoints never deadlock
            if need_wd_stop:
                if self.spec.robot == "g1":
                    ok, _, err = self._call_client_rpc("SetVelocity", 0.0, 0.0, 0.0, 1.0)
                else:
                    ok, _, err = self._call_client_rpc("StopMove")
                with self._lock:
                    if ok:
                        if not self.estop_latched:
                            self._commanded_mode = "stand"
                        self._stop_retry_pending = False
                        self._stop_retry_count = 0
                    else:
                        self._last_sdk_error = err
                        self.estop_latched = True
                        self.estop_event_id += 1
                        self._commanded_mode = "estop"
                        self._stop_retry_pending = True
                        self._stop_retry_count += 1
            elif need_retry_stop:
                ok, errs = self._invoke_hardware_stop()
                with self._lock:
                    if ok:
                        self._stop_retry_pending = False
                        self._stop_retry_count = 0
                    else:
                        self._last_sdk_error = "; ".join(errs)
                        self._stop_retry_count += 1

            if low_msg is None:
                self._stop_event.wait(0.02)

    def _ingest_bms_locked(self, msg: Any, now: float) -> None:
        soc = getattr(msg, "soc", None)
        if is_finite_real(soc):
            self._battery_pct = max(0.0, min(100.0, float(soc)))
            self._last_bms_mono = now

    def _ingest_lowstate_locked(self, msg: Any, now: float) -> None:
        temps: List[float] = []
        for m in getattr(msg, "motor_state", ()) or ():
            t = getattr(m, "temperature", None)
            if isinstance(t, (list, tuple, bytes, bytearray)):
                temps.extend(float(x) for x in t if is_finite_real(x))
            elif is_finite_real(t):
                temps.append(float(t))
        if temps:
            self._temp_c = max(-20.0, min(120.0, max(temps)))

        # Go2/B2 embed bms_state inside LowState_; G1 gets battery from rt/lf/bmsstate
        if self.spec.robot != "g1":
            bms = getattr(msg, "bms_state", None)
            soc = getattr(bms, "soc", None) if bms is not None else None
            if is_finite_real(soc):
                self._battery_pct = max(0.0, min(100.0, float(soc)))
                self._last_bms_mono = now

        imu = getattr(msg, "imu_state", None)
        rpy = getattr(imu, "rpy", None) if imu is not None else None
        if rpy is not None and len(rpy) >= 3 and is_finite_real(rpy[2]):
            self._pose["yaw"] = round(float(rpy[2]), 4)

        self._last_lowstate_mono = now
        self._seq += 1
        ts_ms = round((now - self._started_mono) * 1000.0, 2)
        self.bridge.ingest(
            {
                "schema": STATE_SCHEMA,
                "robot_profile": self.spec.profile,
                "seq": self._seq,
                "timestamp_ms": ts_ms,
                "mode": "estop" if self.estop_latched else (self._commanded_mode if self._commanded_mode in ("idle", "stand", "walk", "damping", "estop") else "idle"),
                "battery_soc_pct": round(self._battery_pct if self._battery_pct is not None else 0.0, 2),
                "max_motor_temp_c": round(self._temp_c if self._temp_c is not None else 0.0, 2),
                "torso_grav_z": round(self._torso_grav_z, 4),
                "estop_active": self.estop_latched,
                "fault_codes": list(self._fault_codes),
            }
        )

    def _ingest_sportstate_locked(self, msg: Any, now: float) -> None:
        self._last_sport_mono = now
        pos = getattr(msg, "position", None)
        vel = getattr(msg, "velocity", None)
        yaw_spd = getattr(msg, "yaw_speed", None)
        imu = getattr(msg, "imu_state", None)
        rpy = getattr(imu, "rpy", None) if imu is not None else None
        if rpy is not None and len(rpy) >= 3 and is_finite_real(rpy[2]):
            self._pose["yaw"] = round(float(rpy[2]), 4)
        if pos is not None and len(pos) >= 2 and is_finite_real(pos[0]) and is_finite_real(pos[1]):
            self._pose["x"] = round(float(pos[0]), 3)
            self._pose["y"] = round(float(pos[1]), 3)
            self._trail.append(dict(self._pose))
        if vel is not None and len(vel) >= 2 and is_finite_real(vel[0]) and is_finite_real(vel[1]):
            self._velocity["vx"] = round(float(vel[0]), 3)
            self._velocity["vy"] = round(float(vel[1]), 3)
        if is_finite_real(yaw_spd):
            self._velocity["vyaw"] = round(float(yaw_spd), 3)
        raw_mode = getattr(msg, "mode", None)
        if isinstance(raw_mode, int) and not isinstance(raw_mode, bool):
            self._observed_mode = f"sdk2_mode_{raw_mode}"
        err_code = getattr(msg, "error_code", 0)
        if isinstance(err_code, int) and not isinstance(err_code, bool) and err_code != 0:
            code_str = f"SPORT_ERROR_{err_code}"
            if code_str not in self._fault_codes:
                self._fault_codes.append(code_str)
        elif err_code == 0:
            self._fault_codes = [f for f in self._fault_codes if not f.startswith("SPORT_ERROR_")]

    def _telemetry_age_ms_locked(self, now: float) -> Optional[float]:
        if self._last_lowstate_mono is None:
            return None
        return round((now - self._last_lowstate_mono) * 1000.0, 1)

    def _is_telemetry_fresh_locked(self, now: float) -> bool:
        age = self._telemetry_age_ms_locked(now)
        if age is None or age > self.bridge.max_stale_ms:
            return False
        if self._battery_pct is None or self._last_bms_mono is None:
            return False
        if (now - self._last_bms_mono) * 1000.0 > self.bridge.max_stale_ms:
            return False
        # Go2/B2 derive fault error_code & observed mode from rt/sportmodestate — require fresh sport sample too
        if self.spec.robot in ("go2", "b2"):
            if self._last_sport_mono is None or (now - self._last_sport_mono) * 1000.0 > self.bridge.max_stale_ms:
                return False
        return True

    def _check_motion_preconditions_locked(self) -> Optional[Tuple[str, str]]:
        now = time.monotonic()
        if self._shutting_down or not self._started:
            return ("BLOCKED_NOT_RUNNING", "SDK2 backend is not running or is shutting down.")
        if self._stop_in_progress:
            return ("BLOCKED_STOP_IN_PROGRESS", "Hardware stop RPC is currently in progress.")
        if self.estop_latched:
            return ("BLOCKED_ESTOP_LATCHED", "E-stop is latched; call POST /api/v1/cmd/clear_estop with current estop_event_id.")
        if self.read_only:
            return ("BLOCKED_READ_ONLY", "SDK2 backend runs read-only by default; pass --allow-motion to enable hardware motion.")
        if not self._is_telemetry_fresh_locked(now):
            return ("BLOCKED_STALE_STATE", "Missing or stale rt/lowstate or battery telemetry from robot.")
        if self._fault_codes:
            return ("BLOCKED_ROBOT_FAULT", f"Active hardware fault_codes: {self._fault_codes}")
        if self._battery_pct is None or self._battery_pct < self.spec.min_battery_pct:
            return ("BLOCKED_LOW_BATTERY", f"Battery {self._battery_pct}% < {self.spec.min_battery_pct:.1f}%")
        if self._temp_c is None or self._temp_c >= self.spec.max_temp_c:
            return ("BLOCKED_OVER_TEMP", f"Motor temp {self._temp_c} C >= {self.spec.max_temp_c:.1f} C")
        return None

    def get_state(self) -> Dict[str, Any]:
        with self._lock:
            now = time.monotonic()
            age_ms = self._telemetry_age_ms_locked(now)
            fresh = self._is_telemetry_fresh_locked(now)
            latest = self.bridge.latest.to_dict() if self.bridge.latest else {
                "schema": STATE_SCHEMA,
                "robot_profile": self.spec.profile,
                "seq": 0,
                "timestamp_ms": 0.0,
                "mode": "estop" if self.estop_latched else self._commanded_mode,
                "battery_soc_pct": self._battery_pct or 0.0,
                "max_motor_temp_c": self._temp_c or 0.0,
                "torso_grav_z": self._torso_grav_z,
                "estop_active": self.estop_latched,
                "fault_codes": list(self._fault_codes),
            }
            return {
                **latest,
                "backend": self.backend_name,
                "robot": self.spec.robot,
                "iface": self.iface,
                "domain_id": self.domain_id,
                "read_only": self.read_only,
                "estop_latched": self.estop_latched,
                "estop_event_id": self.estop_event_id,
                "commanded_mode": self._commanded_mode,
                "observed_mode": self._observed_mode,
                "telemetry_connected": fresh,
                "telemetry_age_ms": age_ms,
                "stop_retry_pending": self._stop_retry_pending,
                "last_sdk_error": self._last_sdk_error,
                "pose": dict(self._pose),
                "velocity": dict(self._velocity),
                "velocity_caps": {
                    "max_vx_mps": self.max_vx,
                    "max_vy_mps": self.max_vy,
                    "max_vyaw_rps": self.max_vyaw,
                },
                "last_action": self.last_action,
                "commands_total": self.commands_total,
                "trail": list(self._trail),
            }

    def cmd_walk(self, vx: float, vy: float = 0.0, vyaw: float = 0.0) -> Dict[str, Any]:
        vx_f = _validate_velocity_component(vx, "vx")
        vy_f = _validate_velocity_component(vy, "vy")
        vyaw_f = _validate_velocity_component(vyaw, "vyaw")
        with self._lock:
            self.commands_total += 1
            blocked = self._check_motion_preconditions_locked()
            if blocked is not None:
                return {
                    "accepted": False,
                    "status": blocked[0],
                    "reason": blocked[1],
                    "estop_latched": self.estop_latched,
                    "estop_event_id": self.estop_event_id,
                }
            c_vx, cl1 = _clamp_sym(vx_f, self.max_vx)
            c_vy, cl2 = _clamp_sym(vy_f, self.max_vy)
            c_vyaw, cl3 = _clamp_sym(vyaw_f, self.max_vyaw)

        if self.spec.robot == "g1":
            # Official G1 LocoClient.SetVelocity returns integer RPC code (LocoClient.Move discards return value)
            ok, rc, err = self._call_client_rpc("SetVelocity", c_vx, c_vy, c_vyaw, 1.0, require_motion_ok=True)
        else:
            ok, rc, err = self._call_client_rpc("Move", c_vx, c_vy, c_vyaw, require_motion_ok=True)
        with self._lock:
            self.last_action = "walk"
            if not ok or self.estop_latched:
                if err:
                    self._last_sdk_error = err
                return {
                    "accepted": False,
                    "status": "BLOCKED_ESTOP_LATCHED" if self.estop_latched else "SDK2_RPC_FAILED",
                    "sdk_ok": ok,
                    "sdk_code": rc,
                    "reason": err or "E-stop latched concurrently during walk dispatch.",
                    "estop_latched": self.estop_latched,
                }
            self._commanded_mode = "walk" if (abs(c_vx) > 0.0 or abs(c_vy) > 0.0 or abs(c_vyaw) > 0.0) else "stand"
            self.last_cmd_mono = time.monotonic()
            return {
                "accepted": True,
                "status": "SDK2_MOVE_DISPATCHED",
                "sdk_ok": True,
                "sdk_code": 0,
                "commanded_mode": self._commanded_mode,
                "observed_mode": self._observed_mode,
                "clamped": cl1 or cl2 or cl3,
                "applied_velocity": {"vx": round(c_vx, 4), "vy": round(c_vy, 4), "vyaw": round(c_vyaw, 4)},
                "estop_latched": False,
            }

    def cmd_stand(self) -> Dict[str, Any]:
        with self._lock:
            self.commands_total += 1
            blocked = self._check_motion_preconditions_locked()
            if blocked is not None:
                return {
                    "accepted": False,
                    "status": blocked[0],
                    "reason": blocked[1],
                    "estop_latched": self.estop_latched,
                    "estop_event_id": self.estop_event_id,
                }

        # Official unitree_sdk2py: G1 SetBalanceMode(0) returns integer RPC code (BalanceStand(0) returns None); Go2/B2 BalanceStand() returns int
        if self.spec.robot == "g1":
            ok, rc, err = self._call_client_rpc("SetBalanceMode", 0, require_motion_ok=True)
        else:
            ok, rc, err = self._call_client_rpc("BalanceStand", require_motion_ok=True)

        with self._lock:
            self.last_action = "stand"
            if not ok or self.estop_latched:
                if err:
                    self._last_sdk_error = err
                return {
                    "accepted": False,
                    "status": "BLOCKED_ESTOP_LATCHED" if self.estop_latched else "SDK2_RPC_FAILED",
                    "sdk_ok": ok,
                    "sdk_code": rc,
                    "reason": err or "E-stop latched concurrently during stand dispatch.",
                    "estop_latched": self.estop_latched,
                }
            self._commanded_mode = "stand"
            return {
                "accepted": True,
                "status": "SDK2_STAND_DISPATCHED",
                "sdk_ok": True,
                "sdk_code": 0,
                "commanded_mode": self._commanded_mode,
                "observed_mode": self._observed_mode,
                "estop_latched": False,
            }

    def cmd_damp(self) -> Dict[str, Any]:
        """Unconditional hardware damping stop — NEVER gated by read_only or telemetry staleness."""
        with self._lock:
            self.commands_total += 1
            self._stop_in_progress = True
            self.last_action = "damp"
            if not self.estop_latched:
                self._commanded_mode = "damping"
        try:
            ok, errs = self._invoke_hardware_stop()
        finally:
            with self._lock:
                self._stop_in_progress = False
        with self._lock:
            if not ok:
                self.estop_latched = True
                self.estop_event_id += 1
                self._commanded_mode = "estop"
                self._stop_retry_pending = True
                self._stop_retry_count = 0
                self._last_sdk_error = "; ".join(errs)
            return {
                "accepted": ok,
                "status": "SDK2_DAMPING_EXECUTED" if ok else "SDK2_DAMPING_RPC_FAILED_LATCHED",
                "sdk_ok": ok,
                "sdk_errors": errs,
                "commanded_mode": self._commanded_mode,
                "observed_mode": self._observed_mode,
                "estop_latched": self.estop_latched,
                "estop_event_id": self.estop_event_id,
            }

    def cmd_estop(self) -> Dict[str, Any]:
        """Unconditional latched hardware E-stop — NEVER gated; asserts software latch before & regardless of RPC result."""
        with self._lock:
            self.commands_total += 1
            self._stop_in_progress = True
            self.estop_latched = True
            self.estop_event_id += 1
            ev_id = self.estop_event_id
            self._commanded_mode = "estop"
            self.last_action = "estop"
        try:
            ok, errs = self._invoke_hardware_stop()
        finally:
            with self._lock:
                self._stop_in_progress = False
        with self._lock:
            if not ok:
                self._stop_retry_pending = True
                self._stop_retry_count = 0
                self._last_sdk_error = "; ".join(errs)
            else:
                self._stop_retry_pending = False
            return {
                "accepted": ok,
                "status": "SDK2_ESTOP_LATCHED" if ok else "SDK2_ESTOP_LATCHED_RPC_FAILED",
                "sdk_ok": ok,
                "sdk_errors": errs,
                "commanded_mode": self._commanded_mode,
                "observed_mode": self._observed_mode,
                "estop_latched": True,
                "estop_event_id": ev_id,
            }

    def cmd_clear_estop(
        self,
        *,
        operator_confirmed: bool,
        fault_cleared: bool,
        estop_event_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        if operator_confirmed is not True or fault_cleared is not True:
            return {
                "accepted": False,
                "status": "REJECTED_CLEAR_PRECONDITION",
                "reason": "Both operator_confirmed=true and fault_cleared=true strict booleans are required.",
                "estop_latched": self.estop_latched,
                "estop_event_id": self.estop_event_id,
            }
        with self._lock:
            self.commands_total += 1
            now = time.monotonic()
            if self._stop_in_progress:
                return {
                    "accepted": False,
                    "status": "BLOCKED_STOP_IN_PROGRESS",
                    "reason": "Cannot clear E-stop while hardware stop RPC is still in progress.",
                    "estop_latched": self.estop_latched,
                    "estop_event_id": self.estop_event_id,
                }
            if isinstance(estop_event_id, bool) or not isinstance(estop_event_id, int) or estop_event_id != self.estop_event_id:
                return {
                    "accepted": False,
                    "status": "REJECTED_EVENT_ID_MISMATCH",
                    "reason": f"SDK2 clear_estop requires exact current estop_event_id={self.estop_event_id}.",
                    "estop_latched": self.estop_latched,
                    "estop_event_id": self.estop_event_id,
                }
            if not self._is_telemetry_fresh_locked(now):
                return {
                    "accepted": False,
                    "status": "BLOCKED_STALE_STATE",
                    "reason": "Cannot clear hardware E-stop without fresh rt/lowstate and battery telemetry.",
                    "estop_latched": self.estop_latched,
                    "estop_event_id": self.estop_event_id,
                }
            if self._fault_codes or self._stop_retry_pending:
                return {
                    "accepted": False,
                    "status": "BLOCKED_ACTIVE_FAULT",
                    "reason": "Cannot clear hardware E-stop while hardware faults or stop retries remain active.",
                    "estop_latched": self.estop_latched,
                    "estop_event_id": self.estop_event_id,
                }
            if (self._temp_c is not None and self._temp_c >= self.spec.max_temp_c) or (
                self._battery_pct is not None and self._battery_pct < self.spec.min_battery_pct
            ):
                return {
                    "accepted": False,
                    "status": "BLOCKED_ACTIVE_FAULT",
                    "reason": "Cannot clear hardware E-stop while over-temperature or low-battery persists.",
                    "estop_latched": self.estop_latched,
                    "estop_event_id": self.estop_event_id,
                }
            self.estop_latched = False
            self._commanded_mode = "idle"
            self.bridge.clear_fault_trust(operator_confirmed=True, fault_cleared=True)
            self.last_action = "clear_estop"
            return {
                "accepted": True,
                "status": "ESTOP_CLEARED_TO_IDLE",
                "commanded_mode": self._commanded_mode,
                "observed_mode": self._observed_mode,
                "estop_latched": False,
                "estop_event_id": self.estop_event_id,
            }


def create_backend(
    *,
    backend: str = "sim",
    robot: str = "g1",
    iface: str = "eth0",
    domain_id: int = 0,
    read_only: Optional[bool] = None,
    watchdog_ms: float = 1000.0,
    safety_scale: float = SAFETY_SCALE_DEFAULT,
) -> RobotBackend:
    kind = backend.strip().lower()
    if kind == "sim":
        return SimPhysicsBackend(
            robot=robot,
            read_only=False if read_only is None else read_only,
            watchdog_ms=watchdog_ms,
            safety_scale=safety_scale,
        )
    if kind == "sdk2":
        return UnitreeSDK2Backend(
            robot=robot,
            iface=iface,
            domain_id=domain_id,
            read_only=True if read_only is None else read_only,
            watchdog_ms=watchdog_ms,
            safety_scale=safety_scale,
        )
    raise ValueError(f"Unsupported backend '{backend}'; expected 'sim' or 'sdk2'")
