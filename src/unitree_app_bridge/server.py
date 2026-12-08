"""Hardened pure-stdlib local HTTP + SSE + RFC 6455 WebSocket server (`unitree-bridge`) for Unitree robots."""

from __future__ import annotations

import argparse
import base64
import binascii
import hashlib
import hmac
import ipaddress
import json
import secrets
import select
import socket
import struct
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

from .backends import RobotBackend, create_backend
from .dashboard import DASHBOARD_HTML

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_HTTP_BODY_BYTES = 16384
MAX_WS_PAYLOAD_BYTES = 16384
MAX_WS_CONTROL_BYTES = 125
MAX_CONCURRENT_CONNECTIONS = 32
MAX_WS_CMDS_PER_SEC = 40.0
HTTP_SOCKET_TIMEOUT_S = 5.0
WS_FRAME_DEADLINE_S = 1.5
VALID_WS_CLOSE_CODES = frozenset({1000, 1001, 1002, 1003, 1007, 1008, 1009, 1010, 1011})


def _is_loopback_host(host: str) -> bool:
    h = host.strip().lower()
    if h == "localhost":
        return True
    try:
        return ipaddress.ip_address(h.strip("[]")).is_loopback
    except ValueError:
        return False


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"Non-standard JSON constant {token!r} is rejected")


def _parse_strict_json_bytes(raw: bytes) -> Dict[str, Any]:
    if not raw or not raw.strip():
        return {}
    if len(raw) > MAX_HTTP_BODY_BYTES:
        raise ValueError(f"Payload exceeds {MAX_HTTP_BODY_BYTES} bytes")
    try:
        obj = json.loads(raw.decode("utf-8"), parse_constant=_reject_json_constant)
    except RecursionError as exc:
        raise ValueError("JSON nesting depth exceeded safe limit") from exc
    if not isinstance(obj, dict):
        raise ValueError("JSON request body must be an object")
    return obj


def _ws_encode_frame(payload: bytes, opcode: int = 0x1) -> bytes:
    """Encode an unmasked server->client RFC 6455 WebSocket frame."""
    header = bytearray([0x80 | (opcode & 0x0F)])
    n = len(payload)
    if n < 126:
        header.append(n)
    elif n < 65536:
        header.append(126)
        header.extend(struct.pack("!H", n))
    else:
        header.append(127)
        header.extend(struct.pack("!Q", n))
    return bytes(header) + payload


def _ws_close_frame(code: int = 1000) -> bytes:
    return _ws_encode_frame(struct.pack("!H", code), opcode=0x8)


class _BufferedSocketReader:
    """Preserves any bytes already buffered by HTTP rfile before reading from the raw socket with a hard deadline."""

    def __init__(self, conn: socket.socket, prebuffer: bytes = b"") -> None:
        self.conn = conn
        self._buf = bytearray(prebuffer)

    def has_buffered(self) -> bool:
        return len(self._buf) > 0

    def recv_exact(self, n: int, deadline: float) -> Optional[bytes]:
        while len(self._buf) < n:
            rem = deadline - time.monotonic()
            if rem <= 0:
                raise TimeoutError("WebSocket frame deadline exceeded")
            ready, _, _ = select.select([self.conn], [], [], min(rem, 0.2))
            if not ready:
                continue
            chunk = self.conn.recv(max(4096, n - len(self._buf)))
            if not chunk:
                return None
            self._buf.extend(chunk)
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out


class _WsProtocolError(Exception):
    def __init__(self, close_code: int, message: str) -> None:
        super().__init__(message)
        self.close_code = close_code


def _ws_read_single_frame(reader: _BufferedSocketReader, deadline: float) -> Optional[Tuple[bool, int, bytes]]:
    """Read one client->server RFC 6455 frame enforcing MASK=1, RSV=0, control limits, and payload cap."""
    head = reader.recv_exact(2, deadline)
    if head is None:
        return None
    b0, b1 = head[0], head[1]
    fin = bool(b0 & 0x80)
    rsv = b0 & 0x70
    opcode = b0 & 0x0F
    masked = bool(b1 & 0x80)
    length = b1 & 0x7F

    if rsv != 0:
        raise _WsProtocolError(1002, "Non-zero RSV bits without negotiated extension")
    if not masked:
        raise _WsProtocolError(1002, "Client->server WebSocket frames must be masked")
    if opcode not in (0x0, 0x1, 0x2, 0x8, 0x9, 0xA):
        raise _WsProtocolError(1002, f"Unsupported WebSocket opcode 0x{opcode:x}")
    if opcode >= 0x8:
        if not fin:
            raise _WsProtocolError(1002, "Control frames must not be fragmented")
        if length > MAX_WS_CONTROL_BYTES:
            raise _WsProtocolError(1002, "Control frame payload exceeds 125 bytes")

    if length == 126:
        ext = reader.recv_exact(2, deadline)
        if ext is None:
            return None
        length = struct.unpack("!H", ext)[0]
        if length < 126:
            raise _WsProtocolError(1002, "Non-minimal 16-bit WebSocket payload length encoding")
    elif length == 127:
        ext = reader.recv_exact(8, deadline)
        if ext is None:
            return None
        length = struct.unpack("!Q", ext)[0]
        if length < 65536:
            raise _WsProtocolError(1002, "Non-minimal 64-bit WebSocket payload length encoding")
    if length > MAX_WS_PAYLOAD_BYTES:
        raise _WsProtocolError(1009, "WebSocket frame exceeds 16 KiB limit")

    mask_key = reader.recv_exact(4, deadline)
    if mask_key is None:
        return None
    payload = reader.recv_exact(length, deadline) if length > 0 else b""
    if payload is None:
        return None
    unmasked = bytes(payload[i] ^ mask_key[i & 3] for i in range(len(payload)))
    return fin, opcode, unmasked


def _build_openapi_spec() -> Dict[str, Any]:
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "Unitree Unified Local Control & Telemetry Bridge",
            "version": "2.0.0",
            "description": "Hardened local HTTP, SSE & WebSocket bridge for Unitree robots with unconditional E-stop priority.",
        },
        "paths": {
            "/api/v1/health": {"get": {"summary": "Bridge health, robot profile, auth requirement, and velocity caps"}},
            "/api/v1/state": {"get": {"summary": "Latest normalized robot telemetry, pose, velocity, and watchdog state"}},
            "/api/v1/events": {"get": {"summary": "Server-Sent Events (text/event-stream) live telemetry feed"}},
            "/ws": {"get": {"summary": "RFC 6455 WebSocket bidirectional telemetry + command stream"}},
            "/api/v1/cmd/walk": {
                "post": {
                    "summary": "Command planar velocity (vx, vy, vyaw) subject to 0.90x clamping, watchdog, and E-stop interlock",
                    "requestBody": {
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "vx": {"type": "number"},
                                        "vy": {"type": "number"},
                                        "vyaw": {"type": "number"},
                                    },
                                }
                            }
                        }
                    },
                }
            },
            "/api/v1/cmd/stand": {"post": {"summary": "Enter balance stand (blocked while E-stop is latched)"}},
            "/api/v1/cmd/damp": {"post": {"summary": "Unconditional damping stop (never gated for authorized callers)"}},
            "/api/v1/cmd/estop": {"post": {"summary": "Unconditional latched emergency stop (never gated for authorized callers)"}},
            "/api/v1/cmd/clear_estop": {
                "post": {
                    "summary": "Explicitly clear E-stop latch (requires operator_confirmed=true, fault_cleared=true, and current estop_event_id on SDK2)",
                }
            },
        },
    }


def _dispatch_bridge_command(backend: RobotBackend, cmd_name: str, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    if cmd_name == "estop":
        res = backend.cmd_estop()
        return (200 if res.get("accepted") else 503), res
    if cmd_name == "damp":
        res = backend.cmd_damp()
        return (200 if res.get("accepted") else 503), res
    if cmd_name == "stand":
        res = backend.cmd_stand()
        return (200 if res.get("accepted") else 409), res
    if cmd_name == "walk":
        res = backend.cmd_walk(
            vx=body.get("vx", 0.0),
            vy=body.get("vy", 0.0),
            vyaw=body.get("vyaw", 0.0),
        )
        return (200 if res.get("accepted") else 409), res
    if cmd_name == "clear_estop":
        res = backend.cmd_clear_estop(
            operator_confirmed=body.get("operator_confirmed", False),
            fault_cleared=body.get("fault_cleared", False),
            estop_event_id=body.get("estop_event_id"),
        )
        return (200 if res.get("accepted") else 409), res
    return 404, {"accepted": False, "status": "UNKNOWN_COMMAND", "reason": f"Unknown command {cmd_name!r}"}


class BridgeHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: Tuple[str, int],
        backend: RobotBackend,
        *,
        auth_token: Optional[str] = None,
        max_connections: int = MAX_CONCURRENT_CONNECTIONS,
    ) -> None:
        self.backend = backend
        self.auth_token: Optional[str] = auth_token
        self.shutdown_event = threading.Event()
        cap = max(4, int(max_connections))
        self._conn_sem = threading.BoundedSemaphore(cap)
        # Reserve half of worker capacity strictly for short-lived HTTP requests (so stalled SSE/WS streams never block E-stop)
        self._stream_sem = threading.BoundedSemaphore(max(1, cap // 2))
        super().__init__(server_address, BridgeRequestHandler)
        bound_host, bound_port = self.server_address[:2]
        allowed = {f"127.0.0.1:{bound_port}", f"localhost:{bound_port}", f"[::1]:{bound_port}", f"{bound_host}:{bound_port}"}
        if bound_port == 80:
            allowed |= {"127.0.0.1", "localhost", "[::1]", bound_host}
        self.allowed_hosts = frozenset(h.lower() for h in allowed)

    def process_request(self, request: Any, client_address: Any) -> None:
        if not self._conn_sem.acquire(blocking=False):
            busy_body = b'{"accepted":false,"status":"SERVER_BUSY"}\n'
            try:
                request.sendall(
                    b"HTTP/1.1 503 Service Unavailable\r\nContent-Type: application/json\r\n"
                    + f"Content-Length: {len(busy_body)}\r\nConnection: close\r\n\r\n".encode("ascii")
                    + busy_body
                )
            except OSError:
                pass
            self.shutdown_request(request)
            return
        super().process_request(request, client_address)

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._conn_sem.release()

    def shutdown(self) -> None:
        self.shutdown_event.set()
        super().shutdown()


class BridgeRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = HTTP_SOCKET_TIMEOUT_S

    def setup(self) -> None:
        super().setup()
        self.connection.settimeout(HTTP_SOCKET_TIMEOUT_S)

    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def _add_security_headers(self) -> None:
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'",
        )

    def _send_json(self, code: int, payload: Dict[str, Any], *, close: bool = False) -> None:
        raw = json.dumps(payload, ensure_ascii=True, allow_nan=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self._add_security_headers()
        if close:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        self.wfile.write(raw)

    def _send_html(self, html: str) -> None:
        raw = html.encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self._add_security_headers()
        self.end_headers()
        self.wfile.write(raw)

    def _check_host_and_origin(self, *, require_origin_match: bool) -> bool:
        srv: BridgeHTTPServer = self.server  # type: ignore[assignment]
        host_hdr = (self.headers.get("Host") or "").strip().lower()
        if not host_hdr or host_hdr not in srv.allowed_hosts:
            self._send_json(403, {"accepted": False, "status": "FORBIDDEN_HOST"}, close=True)
            return False
        origin = (self.headers.get("Origin") or "").strip()
        if origin:
            parsed_o = urlparse(origin)
            if parsed_o.scheme not in ("http", "https") or (parsed_o.netloc or "").lower() not in srv.allowed_hosts:
                self._send_json(403, {"accepted": False, "status": "FORBIDDEN_ORIGIN"}, close=True)
                return False
        elif require_origin_match:
            # Non-browser clients (curl/Python) omit Origin; browser cross-site requests always send Origin
            pass
        return True

    def _check_auth(self, query: str = "", *, allow_query_token: bool = False) -> bool:
        srv: BridgeHTTPServer = self.server  # type: ignore[assignment]
        expected = srv.auth_token
        if not expected:
            return True
        auth_hdr = (self.headers.get("Authorization") or "").strip()
        supplied = ""
        if auth_hdr.lower().startswith("bearer "):
            supplied = auth_hdr[7:].strip()
        elif allow_query_token and query:
            tok_list = parse_qs(query).get("token")
            if tok_list:
                supplied = tok_list[0].strip()
        if not supplied or not hmac.compare_digest(supplied, expected):
            self._send_json(401, {"accepted": False, "status": "UNAUTHORIZED", "reason": "Valid Bearer token required."}, close=True)
            return False
        return True

    def do_GET(self) -> None:
        if not self._check_host_and_origin(require_origin_match=False):
            return
        parsed = urlparse(self.path)
        path = parsed.path
        srv: BridgeHTTPServer = self.server  # type: ignore[assignment]
        backend = srv.backend

        if path in ("/", "/index.html"):
            self._send_html(DASHBOARD_HTML)
            return
        if path == "/api/v1/health":
            health = backend.get_health()
            health["version"] = "2.0.0"
            health["auth_required"] = bool(srv.auth_token)
            self._send_json(200, health)
            return
        if path == "/openapi.json":
            self._send_json(200, _build_openapi_spec())
            return
        # Allow query token ONLY on browser EventSource/WebSocket upgrade endpoints where custom headers are unsupported
        allow_q = path in ("/ws", "/api/v1/events")
        if not self._check_auth(parsed.query, allow_query_token=allow_q):
            return
        if path == "/api/v1/state":
            self._send_json(200, backend.get_state())
            return
        if path == "/api/v1/events":
            self._handle_sse(parsed.query)
            return
        if path == "/ws":
            self._handle_websocket()
            return
        self._send_json(404, {"error": "NOT_FOUND", "path": path})

    def do_POST(self) -> None:
        if not self._check_host_and_origin(require_origin_match=True):
            return
        parsed = urlparse(self.path)
        path = parsed.path
        # Command POSTs strictly require Authorization: Bearer header (never URL query tokens)
        if not self._check_auth("", allow_query_token=False):
            return

        backend: RobotBackend = self.server.backend  # type: ignore[attr-defined]

        # H2: Dispatch unconditional E-stop & damp IMMEDIATELY after headers+auth — NEVER wait for body bytes!
        if path == "/api/v1/cmd/estop":
            code, res = _dispatch_bridge_command(backend, "estop", {})
            self._send_json(code, res, close=True)
            return
        if path == "/api/v1/cmd/damp":
            code, res = _dispatch_bridge_command(backend, "damp", {})
            self._send_json(code, res, close=True)
            return

        if not path.startswith("/api/v1/cmd/"):
            self._send_json(404, {"error": "NOT_FOUND", "path": path}, close=True)
            return

        # M1: Strict RFC 9112 framing check (reject Transfer-Encoding, duplicate/ambiguous Content-Length, short reads)
        if self.headers.get("Transfer-Encoding") is not None:
            self._send_json(501, {"accepted": False, "status": "UNSUPPORTED_TRANSFER_ENCODING"}, close=True)
            return
        cl_headers = self.headers.get_all("Content-Length") or []
        if len(cl_headers) > 1:
            self._send_json(400, {"accepted": False, "status": "AMBIGUOUS_CONTENT_LENGTH"}, close=True)
            return
        clen = 0
        if len(cl_headers) == 1:
            cl_str = cl_headers[0].strip()
            if not cl_str.isascii() or not cl_str.isdigit() or len(cl_str) > 10:
                self._send_json(400, {"accepted": False, "status": "INVALID_CONTENT_LENGTH"}, close=True)
                return
            clen = int(cl_str)
            if clen > MAX_HTTP_BODY_BYTES:
                self._send_json(413, {"accepted": False, "status": "PAYLOAD_TOO_LARGE"}, close=True)
                return

        try:
            raw = self.rfile.read(clen) if clen > 0 else b""
        except (TimeoutError, OSError):
            self._send_json(408, {"accepted": False, "status": "REQUEST_BODY_TIMEOUT"}, close=True)
            return
        if len(raw) != clen:
            self._send_json(400, {"accepted": False, "status": "INCOMPLETE_BODY"}, close=True)
            return

        try:
            body = _parse_strict_json_bytes(raw)
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            self._send_json(400, {"accepted": False, "status": "INVALID_JSON", "reason": str(exc)}, close=True)
            return

        cmd_name = path[len("/api/v1/cmd/"):]
        try:
            code, res = _dispatch_bridge_command(backend, cmd_name, body)
        except ValueError as exc:
            self._send_json(400, {"accepted": False, "status": "INVALID_PARAMETER", "reason": str(exc)})
            return
        self._send_json(code, res)

    def _handle_sse(self, query: str) -> None:
        srv: BridgeHTTPServer = self.server  # type: ignore[assignment]
        if not srv._stream_sem.acquire(blocking=False):
            self._send_json(503, {"accepted": False, "status": "STREAM_CAPACITY_REACHED"}, close=True)
            return
        try:
            qs = parse_qs(query)
            try:
                hz = float(qs.get("hz", ["10"])[0])
                hz = max(1.0, min(20.0, hz))
            except ValueError:
                hz = 10.0
            period = 1.0 / hz
            backend = srv.backend
            stop_ev = srv.shutdown_event

            self.connection.settimeout(2.0)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self._add_security_headers()
            self.end_headers()
            self.close_connection = True

            while not stop_ev.is_set():
                line = f"data: {json.dumps(backend.get_state(), ensure_ascii=True, allow_nan=False)}\n\n"
                self.wfile.write(line.encode("utf-8"))
                self.wfile.flush()
                stop_ev.wait(period)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError, OSError):
            return
        finally:
            srv._stream_sem.release()

    def _handle_websocket(self) -> None:
        srv: BridgeHTTPServer = self.server  # type: ignore[assignment]
        # M2: Full RFC 6455 §4.2.1 handshake validation (strict HTTP/1.1, single Key/Version headers, 16-byte key)
        if self.request_version != "HTTP/1.1":
            self._send_json(400, {"error": "WEBSOCKET_REQUIRES_HTTP11"}, close=True)
            return
        key_hdrs = self.headers.get_all("Sec-WebSocket-Key") or []
        ver_hdrs = self.headers.get_all("Sec-WebSocket-Version") or []
        upgrade_tokens = {t.strip().lower() for t in (self.headers.get("Upgrade") or "").split(",") if t.strip()}
        conn_tokens = {t.strip().lower() for t in (self.headers.get("Connection") or "").split(",") if t.strip()}
        key = key_hdrs[0].strip() if len(key_hdrs) == 1 else ""
        ws_ver = ver_hdrs[0].strip() if len(ver_hdrs) == 1 else ""
        try:
            decoded_key = base64.b64decode(key.encode("ascii"), validate=True) if key else b""
        except (ValueError, binascii.Error, UnicodeEncodeError):
            decoded_key = b""

        if "websocket" not in upgrade_tokens or "upgrade" not in conn_tokens or ws_ver != "13" or len(decoded_key) != 16:
            self._send_json(400, {"error": "INVALID_WEBSOCKET_UPGRADE"}, close=True)
            return

        if not srv._stream_sem.acquire(blocking=False):
            self._send_json(503, {"accepted": False, "status": "STREAM_CAPACITY_REACHED"}, close=True)
            return
        try:
            # Non-blockingly drain any bytes already buffered in HTTP rfile BEFORE taking raw socket ownership
            prebuffer = b""
            self.connection.settimeout(0.0)
            try:
                chunk = self.rfile.read1(MAX_WS_PAYLOAD_BYTES) if hasattr(self.rfile, "read1") else b""
                if chunk:
                    prebuffer = chunk
            except (BlockingIOError, OSError):
                pass
            finally:
                self.connection.settimeout(2.0)

            accept = base64.b64encode(hashlib.sha1((key + WS_GUID).encode("ascii")).digest()).decode("ascii")
            resp = (
                "HTTP/1.1 101 Switching Protocols\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
            )
            self.connection.settimeout(2.0)
            self.connection.sendall(resp.encode("ascii"))
            self.close_connection = True

            backend = srv.backend
            stop_ev = srv.shutdown_event
            conn = self.connection
            reader = _BufferedSocketReader(conn, prebuffer)
            last_push = 0.0
            frag_buf = bytearray()
            frag_opcode: Optional[int] = None
            rate_tokens = 10.0
            rate_last = time.monotonic()

            while not stop_ev.is_set():
                now = time.monotonic()
                if (now - last_push) >= 0.1:
                    frame = json.dumps({"type": "state", "data": backend.get_state()}, ensure_ascii=True, allow_nan=False).encode("utf-8")
                    conn.sendall(_ws_encode_frame(frame, opcode=0x1))
                    last_push = now

                if not reader.has_buffered():
                    ready, _, _ = select.select([conn], [], [], 0.05)
                    if not ready:
                        continue

                parsed = _ws_read_single_frame(reader, time.monotonic() + WS_FRAME_DEADLINE_S)
                if parsed is None:
                    break
                fin, opcode, payload = parsed

                if opcode == 0x8:  # Close
                    if len(payload) == 1:
                        conn.sendall(_ws_close_frame(1002))
                        break
                    if len(payload) >= 2:
                        code = struct.unpack("!H", payload[:2])[0]
                        if code not in VALID_WS_CLOSE_CODES and not (3000 <= code <= 4999):
                            conn.sendall(_ws_close_frame(1002))
                            break
                        try:
                            payload[2:].decode("utf-8")
                        except UnicodeDecodeError:
                            conn.sendall(_ws_close_frame(1007))
                            break
                    conn.sendall(_ws_close_frame(1000))
                    break
                if opcode == 0x9:  # Ping -> Pong
                    conn.sendall(_ws_encode_frame(payload, opcode=0xA))
                    continue
                if opcode == 0xA:  # Pong
                    continue

                if opcode in (0x1, 0x2):
                    if frag_opcode is not None:
                        raise _WsProtocolError(1002, "New data frame started before fragmented message completed")
                    if not fin:
                        frag_opcode = opcode
                        frag_buf = bytearray(payload)
                        continue
                    msg_opcode, msg_bytes = opcode, payload
                elif opcode == 0x0:
                    if frag_opcode is None:
                        raise _WsProtocolError(1002, "Unexpected continuation frame")
                    frag_buf.extend(payload)
                    if len(frag_buf) > MAX_WS_PAYLOAD_BYTES:
                        raise _WsProtocolError(1009, "Fragmented message exceeds 16 KiB limit")
                    if not fin:
                        continue
                    msg_opcode, msg_bytes = frag_opcode, bytes(frag_buf)
                    frag_opcode = None
                    frag_buf.clear()
                else:
                    raise _WsProtocolError(1002, "Unhandled opcode")

                if msg_opcode != 0x1:
                    raise _WsProtocolError(1003, "Only UTF-8 text JSON frames are supported")

                try:
                    msg_bytes.decode("utf-8")
                except UnicodeDecodeError as exc:
                    raise _WsProtocolError(1007, "Invalid UTF-8 in WebSocket text frame") from exc

                try:
                    msg = _parse_strict_json_bytes(msg_bytes)
                    cmd_name = str(msg.get("cmd", "")).strip()
                    if cmd_name not in ("estop", "damp"):
                        t_now = time.monotonic()
                        rate_tokens = min(10.0, rate_tokens + (t_now - rate_last) * MAX_WS_CMDS_PER_SEC)
                        rate_last = t_now
                        if rate_tokens < 1.0:
                            ack = {"accepted": False, "status": "RATE_LIMITED", "reason": "Command rate exceeded."}
                        else:
                            rate_tokens -= 1.0
                            _, ack = _dispatch_bridge_command(backend, cmd_name, msg)
                    else:
                        _, ack = _dispatch_bridge_command(backend, cmd_name, msg)
                except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                    ack = {"accepted": False, "status": "INVALID_WS_COMMAND", "reason": str(exc)}
                ack_bytes = json.dumps({"type": "ack", "data": ack}, ensure_ascii=True, allow_nan=False).encode("utf-8")
                conn.sendall(_ws_encode_frame(ack_bytes, opcode=0x1))
        except _WsProtocolError as exc:
            try:
                self.connection.sendall(_ws_close_frame(exc.close_code))
            except OSError:
                pass
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError, OSError):
            return
        finally:
            srv._stream_sem.release()


def create_bridge_server(
    *,
    host: str = "127.0.0.1",
    port: int = 8899,
    backend: str = "sim",
    robot: str = "g1",
    iface: str = "eth0",
    domain_id: int = 0,
    read_only: Optional[bool] = None,
    watchdog_ms: float = 1000.0,
    safety_scale: float = 0.90,
    auth_token: Optional[str] = None,
    allow_non_loopback: bool = False,
) -> BridgeHTTPServer:
    if isinstance(port, bool) or not isinstance(port, int) or not (0 <= port <= 65535):
        raise ValueError(f"port must be an integer in [0, 65535], got {port!r}")
    if not _is_loopback_host(host) and not allow_non_loopback:
        raise ValueError(
            f"Refusing to bind non-loopback address {host!r} without explicit allow_non_loopback=True (--allow-non-loopback)."
        )
    # Require an auth token for ALL hardware SDK2 sessions or non-loopback binds
    resolved_token = auth_token
    if (backend.strip().lower() == "sdk2" or not _is_loopback_host(host)) and not resolved_token:
        resolved_token = secrets.token_urlsafe(24)

    be = create_backend(
        backend=backend,
        robot=robot,
        iface=iface,
        domain_id=domain_id,
        read_only=read_only,
        watchdog_ms=watchdog_ms,
        safety_scale=safety_scale,
    )
    be.start()
    try:
        return BridgeHTTPServer((host, port), be, auth_token=resolved_token)
    except BaseException:
        be.stop()
        raise


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="unitree-bridge",
        description="Hardened local HTTP + SSE + WebSocket control & telemetry bridge for Unitree robots.",
    )
    parser.add_argument("--backend", choices=["sim", "sdk2"], default="sim", help="Robot backend (default: sim).")
    parser.add_argument("--robot", choices=["g1", "h2x", "go2", "b2", "as2"], default="g1", help="Robot profile (sim: all 5; sdk2: g1, go2, b2).")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1; non-loopback requires --allow-non-loopback).")
    parser.add_argument("--port", type=int, default=8899, help="Bind port (default: 8899).")
    parser.add_argument("--iface", default="eth0", help="Ethernet NIC for --backend sdk2 (default: eth0).")
    parser.add_argument("--domain-id", type=int, default=0, help="DDS domain ID for --backend sdk2 (default: 0).")
    parser.add_argument("--watchdog-ms", type=float, default=1000.0, help="Walk command watchdog timeout in [100, 30000] ms (default: 1000).")
    parser.add_argument("--safety-scale", type=float, default=0.90, help="Velocity cap scale in [0.1, 1.0] (default: 0.90).")
    parser.add_argument("--auth-token", default=None, help="Bearer token for API/WebSocket auth (auto-generated when --backend sdk2 or --allow-non-loopback).")
    parser.add_argument("--allow-non-loopback", action="store_true", help="Explicitly allow binding a non-loopback interface (forces Bearer auth).")
    parser.add_argument("--read-only", action="store_true", help="Force read-only telemetry mode (blocks walk/stand; E-stop/damp remain active).")
    parser.add_argument("--allow-motion", action="store_true", help="Explicitly enable hardware motion commands when using --backend sdk2.")
    args = parser.parse_args(argv)

    read_only_opt: Optional[bool]
    if args.read_only:
        read_only_opt = True
    elif args.backend == "sdk2":
        read_only_opt = not args.allow_motion
    else:
        read_only_opt = False

    try:
        server = create_bridge_server(
            host=args.host,
            port=args.port,
            backend=args.backend,
            robot=args.robot,
            iface=args.iface,
            domain_id=args.domain_id,
            read_only=read_only_opt,
            watchdog_ms=args.watchdog_ms,
            safety_scale=args.safety_scale,
            auth_token=args.auth_token,
            allow_non_loopback=args.allow_non_loopback,
        )
    except (ValueError, RuntimeError, OSError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2), file=sys.stderr)
        return 2

    actual_host, actual_port = server.server_address[:2]
    print(
        f"[unitree-bridge v2.0.0] backend={args.backend} robot={args.robot} read_only={server.backend.read_only} "
        f"auth_required={bool(server.auth_token)} listening on http://{actual_host}:{actual_port}",
        flush=True,
    )
    if server.auth_token and not args.auth_token:
        print(f"[AUTH] Ephemeral Bearer token generated for this session: {server.auth_token}", file=sys.stderr, flush=True)
    if args.backend == "sdk2" and not server.backend.read_only:
        print("[SAFETY] Live SDK2 motion enabled — verify wired hardware E-stop & overhead gantry before commanding motion.", flush=True)
    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.backend.stop()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
