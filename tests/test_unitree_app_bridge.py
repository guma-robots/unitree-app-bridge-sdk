import contextlib
import copy
import io
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from unitree_app_bridge.cli import main as cli_main
from unitree_app_bridge.replay_diag import audit_bridge_session
from unitree_app_bridge.state_bridge import STATE_SCHEMA, StateBridge, parse_state_frame
from unitree_app_bridge.task_orchestrator import CMD_SCHEMA, TaskOrchestrator

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
STATE_PATH = EXAMPLES / "sample_robot_state_v1.json"
SESSION_PATH = EXAMPLES / "synthetic_bridge_session_v1.json"


class TestUnitreeAppBridge(unittest.TestCase):
    def setUp(self):
        self.state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        self.session = json.loads(SESSION_PATH.read_text(encoding="utf-8"))

    def test_01_valid_state_parses_across_all_5_unitree_profiles(self):
        for prof in ("g1_29dof", "h2x_31dof", "go2_12dof", "b2_12dof", "as2_12dof"):
            st = copy.deepcopy(self.state)
            st["robot_profile"] = prof
            frame = parse_state_frame(st)
            self.assertEqual(frame.robot_profile, prof)

    def test_02_unhashable_list_robot_profile_raises_value_error(self):
        st = copy.deepcopy(self.state)
        st["robot_profile"] = ["g1_29dof"]
        with self.assertRaises(ValueError):
            parse_state_frame(st)

    def test_03_rejects_bool_nan_inf_and_huge_int_overflow_in_state(self):
        for field, bad_val in (
            ("battery_soc_pct", math.nan),
            ("battery_soc_pct", 10 ** 400),
            ("battery_soc_pct", True),
            ("max_motor_temp_c", math.inf),
            ("torso_grav_z", -2.5),
            ("estop_active", "false"),
            ("seq", True),
        ):
            st = copy.deepcopy(self.state)
            st[field] = bad_val
            with self.assertRaises(ValueError, msg=f"Expected ValueError for {field}={bad_val!r}"):
                parse_state_frame(st)

    def test_04_state_bridge_enforces_monotonic_timestamps_and_profile_consistency(self):
        br = StateBridge()
        br.ingest(self.state)
        backwards = {**self.state, "seq": 2, "timestamp_ms": 900.0}
        with self.assertRaises(ValueError):
            br.ingest(backwards)
        other_prof = {**self.state, "seq": 2, "timestamp_ms": 1100.0, "robot_profile": "go2_12dof"}
        with self.assertRaises(ValueError):
            br.ingest(other_prof)

    def test_05_nominal_session_audit_passes_cleanly(self):
        rep = audit_bridge_session(self.session)
        self.assertTrue(rep["passed"], rep)
        self.assertEqual(rep["state_frames"], 2)
        self.assertEqual(rep["command_events"], 3)
        self.assertEqual(rep["accepted_commands"], 3)

    def test_06_emergency_stop_and_damping_stop_bypass_nan_timestamp_and_read_only(self):
        br = StateBridge()
        orch = TaskOrchestrator(br, read_only_mode=True)
        for bad_now in (math.nan, math.inf, 10 ** 400):
            r_d = orch.dispatch({"action": "damping_stop"}, now_ms=bad_now)
            self.assertTrue(r_d["accepted"])
            self.assertEqual(r_d["status"], "DAMPING_STOP_EXECUTED")
            r_e = orch.dispatch({"action": "emergency_stop"}, now_ms=bad_now)
            self.assertTrue(r_e["accepted"])
            self.assertTrue(r_e["estop_latched"])
            self.assertTrue(orch.estop_latched)

    def test_07_estop_latch_blocks_motion_until_strict_dual_clear(self):
        br = StateBridge()
        br.ingest(self.state)
        orch = TaskOrchestrator(br)
        orch.dispatch({"action": "emergency_stop"}, now_ms=1010.0)
        r_blk = orch.dispatch({"schema": CMD_SCHEMA, "action": "set_mode", "params": {"target_mode": "walk"}}, now_ms=1020.0)
        self.assertFalse(r_blk["accepted"])
        self.assertEqual(r_blk["status"], "BLOCKED_ESTOP_LATCHED")
        self.assertFalse(orch.clear_estop(operator_confirmed=True, fault_cleared=False))
        self.assertFalse(orch.clear_estop(operator_confirmed="true", fault_cleared=True))  # type: ignore[arg-type]
        self.assertTrue(orch.clear_estop(operator_confirmed=True, fault_cleared=True))
        r_ok = orch.dispatch({"schema": CMD_SCHEMA, "action": "set_mode", "params": {"target_mode": "walk"}}, now_ms=1030.0)
        self.assertTrue(r_ok["accepted"])

    def test_08_read_only_mode_blocks_motion_allows_query(self):
        br = StateBridge()
        br.ingest(self.state)
        orch = TaskOrchestrator(br, read_only_mode=True)
        self.assertTrue(orch.dispatch({"schema": CMD_SCHEMA, "action": "query_state"}, now_ms=1020.0)["accepted"])
        r_m = orch.dispatch({"schema": CMD_SCHEMA, "action": "set_mode", "params": {"target_mode": "walk"}}, now_ms=1020.0)
        self.assertFalse(r_m["accepted"])
        self.assertEqual(r_m["status"], "BLOCKED_READ_ONLY")

    def test_09_stale_telemetry_blocks_motion_fail_closed(self):
        br = StateBridge(max_stale_ms=200.0)
        br.ingest(self.state)
        orch = TaskOrchestrator(br)
        r = orch.dispatch({"schema": CMD_SCHEMA, "action": "navigate_waypoint", "params": {"waypoint_id": "WP_1", "max_vx_mps": 0.4}}, now_ms=1500.0)
        self.assertFalse(r["accepted"])
        self.assertEqual(r["status"], "BLOCKED_STALE_STATE")

    def test_10_low_battery_blocks_motion_fail_closed(self):
        br = StateBridge()
        br.ingest({**self.state, "battery_soc_pct": 10.0})
        orch = TaskOrchestrator(br, min_battery_pct=15.0)
        r = orch.dispatch({"schema": CMD_SCHEMA, "action": "set_mode", "params": {"target_mode": "walk"}}, now_ms=1020.0)
        self.assertFalse(r["accepted"])
        self.assertEqual(r["status"], "BLOCKED_LOW_BATTERY")

    def test_11_over_temp_and_robot_fault_block_motion_fail_closed(self):
        br = StateBridge(max_temp_c=75.0)
        br.ingest({**self.state, "max_motor_temp_c": 80.0})
        orch = TaskOrchestrator(br)
        r1 = orch.dispatch({"schema": CMD_SCHEMA, "action": "set_mode", "params": {"target_mode": "walk"}}, now_ms=1020.0)
        self.assertEqual(r1["status"], "BLOCKED_OVER_TEMP")

        br2 = StateBridge()
        br2.ingest({**self.state, "fault_codes": ["JOINT_OVERCURRENT"]})
        orch2 = TaskOrchestrator(br2)
        r2 = orch2.dispatch({"schema": CMD_SCHEMA, "action": "set_mode", "params": {"target_mode": "walk"}}, now_ms=1020.0)
        self.assertEqual(r2["status"], "BLOCKED_ROBOT_FAULT")

    def test_12_speed_limit_and_overflow_in_params_rejected(self):
        br = StateBridge()
        br.ingest(self.state)
        orch = TaskOrchestrator(br, max_vx_mps=1.0)
        for bad_vx in (2.5, math.nan, 10 ** 400, True):
            r = orch.dispatch({"schema": CMD_SCHEMA, "action": "navigate_waypoint", "params": {"waypoint_id": "WP_1", "max_vx_mps": bad_vx}}, now_ms=1020.0)
            self.assertFalse(r["accepted"])

    def test_13_run_preset_motion_bounds_enforced(self):
        br = StateBridge()
        br.ingest(self.state)
        orch = TaskOrchestrator(br)
        self.assertTrue(orch.dispatch({"schema": CMD_SCHEMA, "action": "run_preset_motion", "params": {"clip_id": "wave_01", "speed_scale": 1.0}}, now_ms=1020.0)["accepted"])
        self.assertFalse(orch.dispatch({"schema": CMD_SCHEMA, "action": "run_preset_motion", "params": {"clip_id": "wave_01", "speed_scale": 2.0}}, now_ms=1030.0)["accepted"])

    def test_14_zero_state_telemetry_session_fails_strict(self):
        no_state = {
            "schema": "guma_unitree_app_session/1.0",
            "session_id": "cmd_only",
            "events": [{"kind": "command", "now_ms": 100.0, "payload": {"schema": CMD_SCHEMA, "action": "query_state"}}],
        }
        rep = audit_bridge_session(no_state)
        self.assertFalse(rep["passed"])
        self.assertTrue(any(f["code"] == "NO_STATE_TELEMETRY" for f in rep["faults"]))

    def test_15_telemetry_gap_flagged_in_session_audit(self):
        gapped = copy.deepcopy(self.session)
        gapped["events"][3]["payload"]["timestamp_ms"] = 5000.0
        rep = audit_bridge_session(gapped, max_stale_ms=500.0)
        self.assertFalse(rep["passed"])
        self.assertTrue(any(f["code"] == "TELEMETRY_WARNING" for f in rep["faults"]))

    def test_16_non_dict_root_and_empty_events_rejected(self):
        self.assertFalse(audit_bridge_session(["bad"])["passed"])
        self.assertFalse(audit_bridge_session({"schema": "guma_unitree_app_session/1.0", "session_id": "x", "events": []})["passed"])

    def test_17_cli_validate_state_and_simulate_bridge_pass(self):
        self.assertEqual(cli_main(["validate-state", "--state", str(STATE_PATH)]), 0)
        self.assertEqual(cli_main(["simulate-bridge"]), 0)

    def test_18_cli_audit_session_strict_passes_on_synthetic_fixture(self):
        self.assertEqual(cli_main(["audit-session", "--session", str(SESSION_PATH), "--strict"]), 0)

    def test_19_cli_audit_session_read_only_strict_exits_1(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cli_main(["audit-session", "--session", str(SESSION_PATH), "--read-only", "--strict"])
        self.assertEqual(rc, 1)
        self.assertFalse(json.loads(buf.getvalue())["passed"])

    def test_20_cli_corrupt_json_returns_structured_json_exit_1(self):
        from unittest import mock

        buf = io.StringIO()
        with mock.patch.object(Path, "read_text", return_value="{bad json"):
            with contextlib.redirect_stdout(buf):
                rc = cli_main(["audit-session", "--session", "virtual_corrupt.json", "--strict"])
        self.assertEqual(rc, 1)
        payload = json.loads(buf.getvalue())
        self.assertFalse(payload["passed"])
        self.assertIn("error", payload)

    def test_21_cli_validate_state_huge_int_returns_structured_json_exit_1(self):
        from unittest import mock

        bad = copy.deepcopy(self.state)
        bad["battery_soc_pct"] = 10 ** 400
        buf = io.StringIO()
        with mock.patch.object(Path, "read_text", return_value=json.dumps(bad)):
            with contextlib.redirect_stdout(buf):
                rc = cli_main(["validate-state", "--state", "virtual_huge_state.json"])
        self.assertEqual(rc, 1)
        self.assertFalse(json.loads(buf.getvalue())["passed"])

    def test_22_unknown_event_kind_and_invalid_bridge_thresholds_rejected(self):
        bad = copy.deepcopy(self.session)
        bad["events"].append({"kind": "mystery", "payload": {}})
        self.assertFalse(audit_bridge_session(bad)["passed"])
        with self.assertRaises(ValueError):
            StateBridge(max_stale_ms=math.nan)
        with self.assertRaises(ValueError):
            TaskOrchestrator(StateBridge(), read_only_mode="true")  # type: ignore[arg-type]

    def test_23_orchestrator_rejects_non_finite_or_non_positive_speed_limits(self):
        for bad_lim in (math.nan, math.inf, -math.inf, 0.0, -1.0, True, 10 ** 400):
            with self.assertRaises(ValueError):
                TaskOrchestrator(StateBridge(), max_vx_mps=bad_lim)  # type: ignore[arg-type]
            with self.assertRaises(ValueError):
                TaskOrchestrator(StateBridge(), max_vy_mps=bad_lim)  # type: ignore[arg-type]
            with self.assertRaises(ValueError):
                TaskOrchestrator(StateBridge(), max_vyaw_rps=bad_lim)  # type: ignore[arg-type]

    def test_24_lateral_and_yaw_speed_ceilings_enforced_in_dispatch(self):
        br = StateBridge()
        br.ingest(self.state)
        orch = TaskOrchestrator(br, max_vx_mps=1.0, max_vy_mps=0.5, max_vyaw_rps=1.0)
        r_vy = orch.dispatch({"schema": CMD_SCHEMA, "action": "navigate_waypoint", "params": {"waypoint_id": "WP_1", "max_vx_mps": 0.5, "max_vy_mps": 0.9}}, now_ms=1020.0)
        self.assertFalse(r_vy["accepted"])
        self.assertEqual(r_vy["status"], "REJECTED_SPEED_LIMIT")
        r_vyaw = orch.dispatch({"schema": CMD_SCHEMA, "action": "navigate_waypoint", "params": {"waypoint_id": "WP_1", "max_vx_mps": 0.5, "max_vyaw_rps": 2.5}}, now_ms=1020.0)
        self.assertFalse(r_vyaw["accepted"])
        self.assertEqual(r_vyaw["status"], "REJECTED_SPEED_LIMIT")
        r_ok = orch.dispatch({"schema": CMD_SCHEMA, "action": "navigate_waypoint", "params": {"waypoint_id": "WP_1", "max_vx_mps": 0.5, "max_vy_mps": 0.3, "max_vyaw_rps": 0.8}}, now_ms=1020.0)
        self.assertTrue(r_ok["accepted"])

    def test_25_contradictory_estop_mode_with_false_flag_rejected(self):
        bad = {**self.state, "mode": "estop", "estop_active": False}
        with self.assertRaises(ValueError):
            parse_state_frame(bad)
        bad_sess = copy.deepcopy(self.session)
        bad_sess["events"][0]["payload"] = bad
        rep = audit_bridge_session(bad_sess)
        self.assertFalse(rep["passed"])
        self.assertTrue(any(f["code"] == "INVALID_STATE_FRAME" for f in rep["faults"]))

    def test_26_missing_command_timestamp_in_replay_fails_closed(self):
        bad_sess = copy.deepcopy(self.session)
        del bad_sess["events"][2]["now_ms"]
        rep = audit_bridge_session(bad_sess)
        self.assertFalse(rep["passed"])
        self.assertTrue(any(f["code"] == "REJECTED_BAD_TIMESTAMP" for f in rep["faults"]))

    def test_27_rejected_contradictory_estop_frame_invalidates_trust_and_blocks_motion(self):
        br = StateBridge()
        br.ingest(self.state)
        orch = TaskOrchestrator(br)
        contradictory = {**self.state, "seq": 2, "timestamp_ms": 1050.0, "mode": "estop", "estop_active": False}
        with self.assertRaises(ValueError):
            br.ingest(contradictory)
        r_blk = orch.dispatch({"schema": CMD_SCHEMA, "action": "set_mode", "params": {"target_mode": "walk"}}, now_ms=1060.0)
        self.assertFalse(r_blk["accepted"])
        self.assertEqual(r_blk["status"], "BLOCKED_ESTOP_LATCHED")
        self.assertTrue(orch.estop_latched)
        # Replay also blocks motion after rejected contradictory E-stop frame
        replay_doc = {
            "schema": "guma_unitree_app_session/1.0",
            "session_id": "contradictory_estop_after_stand",
            "events": [
                {"kind": "state", "payload": self.state},
                {"kind": "state", "payload": contradictory},
                {"kind": "command", "now_ms": 1060.0, "payload": {"schema": CMD_SCHEMA, "action": "set_mode", "params": {"target_mode": "walk"}}},
            ],
        }
        rep = audit_bridge_session(replay_doc)
        self.assertFalse(rep["passed"])
        self.assertEqual(rep["accepted_commands"], 0)
        self.assertTrue(rep["estop_latched"])


if __name__ == "__main__":
    unittest.main()
