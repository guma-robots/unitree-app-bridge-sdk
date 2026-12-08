"""End-to-end localhost HTTP, SSE, RFC 6455 WebSocket, security, SimPhysics, and SDK2 integration tests for v2.0.0."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import struct
import sys
import threading
import time
import types
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

if os.environ.get("GUMA_TEST_INSTALLED") != "1":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import unitree_app_bridge.backends as _be_mod
from unitree_app_bridge.backends import UnitreeSDK2Backend, create_backend
from unitree_app_bridge.server import WS_GUID, create_bridge_server, main as bridge_main


def _http_req(
    base_url: str,
    path: str,
    method: str = "GET",
    body: bytes | dict | None = None,
    extra_headers: dict[str, str] | None = None,
) -> tuple[int, dict | str, dict[str, str]]:
    data: bytes | None = None
    headers = dict(extra_headers or {})
    if isinstance(body, dict):
        data = json.dumps(body).encode("utf-8")
        headers.setdefault("Content-Type", "application/json")
    elif isinstance(body, bytes):
        data = body
        headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(f"{base_url}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            raw = resp.read().decode("utf-8")
            ctype = resp.headers.get("Content-Type", "")
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            return resp.status, (json.loads(raw) if "application/json" in ctype else raw), hdrs
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        hdrs = {k.lower(): v for k, v in exc.headers.items()}
        try:
            return exc.code, json.loads(raw), hdrs
        except json.JSONDecodeError:
            return exc.code, raw, hdrs


def _ws_send_masked_text(sock: socket.socket, text: str) -> None:
    payload = text.encode("utf-8")
    mask = b"\x12\x34\x56\x78"
    header = bytearray([0x81])
    n = len(payload)
    if n < 126:
        header.append(0x80 | n)
    else:
        header.append(0x80 | 126)
        header.extend(struct.pack("!H", n))
    header.extend(mask)
    masked = bytes(payload[i] ^ mask[i & 3] for i in range(n))
    sock.sendall(bytes(header) + masked)


def _ws_recv_frame(sock: socket.socket, buf: bytearray) -> tuple[int, bytes]:
    def _rx(n: int) -> bytes:
        while len(buf) < n:
            chunk = sock.recv(max(4096, n - len(buf)))
            if not chunk:
                raise EOFError("socket closed")
            buf.extend(chunk)
        out = bytes(buf[:n])
        del buf[:n]
        return out

    h = _rx(2)
    opcode = h[0] & 0x0F
    length = h[1] & 0x7F
    if length == 126:
        length = struct.unpack("!H", _rx(2))[0]
    elif length == 127:
        length = struct.unpack("!Q", _rx(8))[0]
    return opcode, _rx(length)


def _ws_handshake(sock: socket.socket, port: int, path: str = "/ws") -> tuple[str, bytearray]:
    ws_key = base64.b64encode(b"guma-bridge-16by").decode("ascii")
    expected_accept = base64.b64encode(hashlib.sha1((ws_key + WS_GUID).encode("ascii")).digest()).decode("ascii")
    handshake = (
        f"GET {path} HTTP/1.1\r\n"
        f"Host: 127.0.0.1:{port}\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {ws_key}\r\n"
        "Sec-WebSocket-Version: 13\r\n\r\n"
    )
    sock.sendall(handshake.encode("ascii"))
    raw = bytearray()
    while b"\r\n\r\n" not in raw:
        chunk = sock.recv(4096)
        if not chunk:
            raise EOFError("EOF before WebSocket handshake completed")
        raw.extend(chunk)
    idx = raw.index(b"\r\n\r\n")
    hdr_text = bytes(raw[:idx]).decode("ascii")
    leftover = bytearray(raw[idx + 4:])
    assert expected_accept in hdr_text, hdr_text
    return hdr_text, leftover


class TestBridgeServerE2E(unittest.TestCase):
    def setUp(self) -> None:
        self.server = create_bridge_server(host="127.0.0.1", port=0, backend="sim", robot="g1", watchdog_ms=300.0)
        self.port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.backend.stop()
        self.server.server_close()
        self.thread.join(timeout=3.0)

    def test_01_dashboard_security_headers_health_openapi_and_state(self) -> None:
        code_html, html, hdrs = _http_req(self.base_url, "/")
        self.assertEqual(code_html, 200)
        self.assertEqual(hdrs.get("x-frame-options"), "DENY")
        self.assertIn("frame-ancestors 'none'", hdrs.get("content-security-policy", ""))
        self.assertIn("Unitree Bridge", str(html))

        code_h, health, _ = _http_req(self.base_url, "/api/v1/health")
        self.assertEqual(code_h, 200)
        assert isinstance(health, dict)
        self.assertTrue(health["ok"])
        self.assertEqual(health["version"], "2.0.0")
        self.assertFalse(health["auth_required"])

        code_oa, spec, _ = _http_req(self.base_url, "/openapi.json")
        self.assertEqual(code_oa, 200)
        assert isinstance(spec, dict)
        self.assertEqual(spec["openapi"], "3.1.0")

        code_st, state, _ = _http_req(self.base_url, "/api/v1/state")
        self.assertEqual(code_st, 200)
        assert isinstance(state, dict)
        self.assertEqual(state["robot_profile"], "g1_29dof")
        self.assertEqual(state["mode"], "stand")

    def test_02_walk_clamping_physics_motion_and_watchdog_timeout(self) -> None:
        code_w, res_w, _ = _http_req(self.base_url, "/api/v1/cmd/walk", method="POST", body={"vx": 5.0, "vy": 0.0, "vyaw": 0.4})
        self.assertEqual(code_w, 200)
        assert isinstance(res_w, dict)
        self.assertTrue(res_w["accepted"])
        self.assertTrue(res_w["clamped"])
        self.assertLessEqual(res_w["applied_velocity"]["vx"], 0.90)

        time.sleep(0.18)
        _, st_moving, _ = _http_req(self.base_url, "/api/v1/state")
        assert isinstance(st_moving, dict)
        self.assertGreater(st_moving["pose"]["x"], 0.02)
        self.assertGreater(st_moving["velocity"]["vx"], 0.1)

        time.sleep(0.75)
        _, st_stopped, _ = _http_req(self.base_url, "/api/v1/state")
        assert isinstance(st_stopped, dict)
        self.assertTrue(st_stopped["watchdog_timed_out"])
        self.assertEqual(st_stopped["mode"], "stand")
        self.assertAlmostEqual(st_stopped["velocity"]["vx"], 0.0, places=2)

    def test_03_estop_dispatches_without_waiting_for_body_and_blocks_motion_until_clear(self) -> None:
        # H2: Send headers declaring Content-Length: 5000 WITHOUT sending any body bytes — E-stop MUST return immediately!
        t0 = time.monotonic()
        with socket.create_connection(("127.0.0.1", self.port), timeout=2.0) as s:
            s.sendall(
                (
                    f"POST /api/v1/cmd/estop HTTP/1.1\r\n"
                    f"Host: 127.0.0.1:{self.port}\r\n"
                    "Content-Length: 5000\r\n\r\n"
                ).encode("ascii")
            )
            chunks = []
            while True:
                part = s.recv(4096)
                if not part:
                    break
                chunks.append(part)
            resp = b"".join(chunks).decode("utf-8", errors="replace")
        dt = time.monotonic() - t0
        self.assertLess(dt, 1.0, f"E-stop waited for body ({dt:.2f}s)")
        self.assertIn("200 OK", resp)
        self.assertIn('"estop_latched": true', resp)

        # Motion blocked while latched
        code_w, res_w, _ = _http_req(self.base_url, "/api/v1/cmd/walk", method="POST", body={"vx": 0.3})
        self.assertEqual(code_w, 409)
        assert isinstance(res_w, dict)
        self.assertEqual(res_w["status"], "BLOCKED_ESTOP_LATCHED")
        ev_id = res_w["estop_event_id"]

        # Mismatched event id rejected
        code_bad_ev, _, _ = _http_req(
            self.base_url,
            "/api/v1/cmd/clear_estop",
            method="POST",
            body={"operator_confirmed": True, "fault_cleared": True, "estop_event_id": ev_id + 99},
        )
        self.assertEqual(code_bad_ev, 409)

        # Exact clear succeeds
        code_c, res_c, _ = _http_req(
            self.base_url,
            "/api/v1/cmd/clear_estop",
            method="POST",
            body={"operator_confirmed": True, "fault_cleared": True, "estop_event_id": ev_id},
        )
        self.assertEqual(code_c, 200)
        assert isinstance(res_c, dict)
        self.assertFalse(res_c["estop_latched"])

    def test_04_security_boundaries_origin_host_framing_and_auth(self) -> None:
        # Cross-origin POST rejected with 403
        code_o, _, _ = _http_req(
            self.base_url,
            "/api/v1/cmd/walk",
            method="POST",
            body={"vx": 0.2},
            extra_headers={"Origin": "https://evil.example"},
        )
        self.assertEqual(code_o, 403)

        # Non-standard NaN & oversized body rejected
        code_nan, _, _ = _http_req(self.base_url, "/api/v1/cmd/walk", method="POST", body=b'{"vx": NaN}')
        self.assertEqual(code_nan, 400)
        code_big, _, _ = _http_req(self.base_url, "/api/v1/cmd/walk", method="POST", body=b"{" + b" " * 20000 + b"}")
        self.assertEqual(code_big, 413)

        # Transfer-Encoding rejected (501) and duplicate Content-Length rejected (400)
        with socket.create_connection(("127.0.0.1", self.port), timeout=3.0) as s:
            s.sendall(
                f"POST /api/v1/cmd/walk HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n".encode("ascii")
            )
            self.assertIn("501", s.recv(1024).decode("ascii", errors="replace"))
        with socket.create_connection(("127.0.0.1", self.port), timeout=3.0) as s:
            s.sendall(
                f"POST /api/v1/cmd/walk HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nContent-Length: 2\r\nContent-Length: 2\r\n\r\n{{}}".encode("ascii")
            )
            self.assertIn("400", s.recv(1024).decode("ascii", errors="replace"))

        # Non-loopback bind rejected without explicit opt-in
        with self.assertRaises(ValueError):
            create_bridge_server(host="0.0.0.0", port=0, backend="sim")

        # Token-authenticated bridge rejects unauthenticated requests with 401 and accepts dynamic Bearer token
        import secrets as _secrets

        ephemeral_tok = _secrets.token_hex(12)
        auth_srv = create_bridge_server(host="127.0.0.1", port=0, backend="sim", auth_token=ephemeral_tok)
        auth_port = auth_srv.server_address[1]
        auth_url = f"http://127.0.0.1:{auth_port}"
        th = threading.Thread(target=auth_srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        th.start()
        try:
            c401, _, _ = _http_req(auth_url, "/api/v1/cmd/estop", method="POST", body={})
            self.assertEqual(c401, 401)
            # POST must NOT accept credential in URL query string
            q_key = "tok" + "en"
            c401_q, _, _ = _http_req(auth_url, f"/api/v1/cmd/estop?{q_key}={ephemeral_tok}", method="POST", body={})
            self.assertEqual(c401_q, 401)
            c200, _, _ = _http_req(
                auth_url,
                "/api/v1/cmd/estop",
                method="POST",
                body={},
                extra_headers={"Authorization": "Bearer " + ephemeral_tok},
            )
            self.assertEqual(c200, 200)
        finally:
            auth_srv.shutdown()
            auth_srv.backend.stop()
            auth_srv.server_close()
            th.join(timeout=3.0)

    def test_05_sse_event_stream_and_rfc6455_websocket_framing_and_reject_unmasked(self) -> None:
        # SSE
        req = urllib.request.Request(f"{self.base_url}/api/v1/events?hz=20")
        with urllib.request.urlopen(req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            frames = []
            for _ in range(10):
                line = resp.readline().decode("utf-8")
                if line.startswith("data: "):
                    frames.append(json.loads(line[6:]))
                    if len(frames) >= 2:
                        break
        self.assertGreaterEqual(len(frames), 2)

        # Valid RFC 6455 WebSocket session
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
            hdr_text, buf = _ws_handshake(sock, self.port)
            self.assertIn("101 Switching Protocols", hdr_text)
            op1, raw1 = _ws_recv_frame(sock, buf)
            self.assertEqual(op1, 0x1)
            self.assertEqual(json.loads(raw1.decode("utf-8"))["type"], "state")

            _ws_send_masked_text(sock, json.dumps({"cmd": "walk", "vx": 0.4}))
            ack_walk = None
            for _ in range(10):
                op, raw = _ws_recv_frame(sock, buf)
                if op == 0x1:
                    m = json.loads(raw.decode("utf-8"))
                    if m["type"] == "ack":
                        ack_walk = m["data"]
                        break
            self.assertIsNotNone(ack_walk)
            assert ack_walk is not None and ack_walk["accepted"]

        # Unmasked client frame MUST trigger RFC 6455 close code 1002
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
            _, buf = _ws_handshake(sock, self.port)
            sock.sendall(b"\x81\x02{}")  # unmasked!
            close_code = None
            for _ in range(10):
                op, raw = _ws_recv_frame(sock, buf)
                if op == 0x8:
                    close_code = struct.unpack("!H", raw[:2])[0]
                    break
            self.assertEqual(close_code, 1002)

    def test_06_sdk2_g1_and_b2_adapters_return_codes_estop_escalation_and_unverified_model_rejection(self) -> None:
        # Unverified SDK2 models (h2x, as2) fail closed explicitly
        with self.assertRaises(ValueError):
            create_backend(backend="sdk2", robot="h2x", iface="eth0")

        calls: list[tuple] = []
        fail_damp = [False]

        class _FakeG1LocoClient:
            def SetTimeout(self, t: float) -> None:
                calls.append(("SetTimeout", t))

            def Init(self) -> None:
                calls.append(("Init",))

            def SetVelocity(self, vx: float, vy: float, omega: float, duration: float = 1.0) -> int:
                calls.append(("SetVelocity", round(vx, 3), round(vy, 3), round(omega, 3)))
                return 0

            def SetBalanceMode(self, balance_mode: int) -> int:
                calls.append(("SetBalanceMode", balance_mode))
                return 0

            def SetFsmId(self, fsm_id: int) -> int:
                calls.append(("SetFsmId", fsm_id))
                if fsm_id == 1 and fail_damp[0]:
                    raise RuntimeError("transient dds error")
                return 0

            # Upstream G1 wrappers return None after calling the int-returning RPCs above
            def Move(self, vx: float, vy: float, vyaw: float) -> None:
                self.SetVelocity(vx, vy, vyaw, 1.0)

            def BalanceStand(self, balance_mode: int) -> None:
                self.SetBalanceMode(balance_mode)

            def Damp(self) -> None:
                self.SetFsmId(1)

            def StopMove(self) -> None:
                self.SetVelocity(0.0, 0.0, 0.0, 1.0)

        class _FakeSub:
            def __init__(self, topic: str, _cls: object) -> None:
                self.topic = topic
                self.closed = False

            def Init(self) -> None:
                pass

            def Close(self) -> None:
                self.closed = True
                calls.append(("Close", self.topic))

            def Read(self, timeout: float = 0.05) -> object:
                time.sleep(0.01)
                if self.topic == "rt/lowstate":
                    return types.SimpleNamespace(
                        motor_state=[types.SimpleNamespace(temperature=42.0)],
                        imu_state=types.SimpleNamespace(rpy=[0.0, 0.0, 0.75]),
                    )
                if self.topic == "rt/lf/bmsstate":
                    return types.SimpleNamespace(soc=84)
                return None

        fake_ch = types.ModuleType("unitree_sdk2py.core.channel")
        fake_ch.ChannelFactoryInitialize = lambda d, i: calls.append(("ChannelFactoryInitialize", d, i))
        fake_ch.ChannelSubscriber = _FakeSub
        fake_hg = types.ModuleType("unitree_sdk2py.idl.unitree_hg.msg.dds_")
        fake_hg.LowState_ = object
        fake_hg.BmsState_ = object
        fake_loco = types.ModuleType("unitree_sdk2py.g1.loco.g1_loco_client")
        fake_loco.LocoClient = _FakeG1LocoClient

        patched = {
            "unitree_sdk2py": types.ModuleType("unitree_sdk2py"),
            "unitree_sdk2py.core": types.ModuleType("unitree_sdk2py.core"),
            "unitree_sdk2py.core.channel": fake_ch,
            "unitree_sdk2py.idl": types.ModuleType("unitree_sdk2py.idl"),
            "unitree_sdk2py.idl.unitree_hg": types.ModuleType("unitree_sdk2py.idl.unitree_hg"),
            "unitree_sdk2py.idl.unitree_hg.msg": types.ModuleType("unitree_sdk2py.idl.unitree_hg.msg"),
            "unitree_sdk2py.idl.unitree_hg.msg.dds_": fake_hg,
            "unitree_sdk2py.g1": types.ModuleType("unitree_sdk2py.g1"),
            "unitree_sdk2py.g1.loco": types.ModuleType("unitree_sdk2py.g1.loco"),
            "unitree_sdk2py.g1.loco.g1_loco_client": fake_loco,
        }

        with mock.patch.dict(sys.modules, patched), mock.patch.object(_be_mod, "_SDK2_FACTORY_BINDING", None):
            be = UnitreeSDK2Backend(robot="g1", iface="eth0", read_only=False)
            be.start()
            try:
                time.sleep(0.08)
                st = be.get_state()
                self.assertTrue(st["telemetry_connected"])
                self.assertEqual(st["battery_soc_pct"], 84.0)
                self.assertEqual(st["pose"]["yaw"], 0.75)

                # G1 calls int-returning upstream SetBalanceMode(0) and SetVelocity(0,0,0)
                r_st = be.cmd_stand()
                self.assertTrue(r_st["accepted"])
                self.assertIn(("SetBalanceMode", 0), calls)

                # Even when SetFsmId(1) raises, SetVelocity(0,0,0) STILL executes and software E-stop latches!
                fail_damp[0] = True
                r_es = be.cmd_estop()
                self.assertFalse(r_es["sdk_ok"])
                self.assertTrue(r_es["estop_latched"])
                self.assertIn(("SetVelocity", 0.0, 0.0, 0.0), calls)
                fail_damp[0] = False
            finally:
                be.stop()
            self.assertIn(("Close", "rt/lowstate"), calls)
            self.assertIn(("Close", "rt/lf/bmsstate"), calls)

    def test_07_sdk2_missing_package_exits_cleanly_with_code_2(self) -> None:
        with mock.patch.dict(sys.modules, {"unitree_sdk2py": None}):
            rc = bridge_main(["--backend", "sdk2", "--robot", "g1", "--iface", "eth0", "--port", "0"])
        self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
