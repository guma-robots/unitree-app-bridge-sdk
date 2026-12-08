"""Unitree unified local HTTP/SSE/WebSocket control & telemetry bridge SDK."""

from .backends import (
    ROBOT_SPECS,
    RobotBackend,
    RobotSpec,
    SimPhysicsBackend,
    UnitreeSDK2Backend,
    create_backend,
)
from .replay_diag import SESSION_SCHEMA, audit_bridge_session
from .server import BridgeHTTPServer, create_bridge_server
from .state_bridge import (
    ALLOWED_MODES,
    STATE_SCHEMA,
    SUPPORTED_ROBOT_PROFILES,
    RobotStateFrame,
    StateBridge,
    parse_state_frame,
)
from .task_orchestrator import ALLOWED_ACTIONS, CMD_SCHEMA, TaskOrchestrator

__version__ = "2.0.0"

__all__ = [
    "__version__",
    "STATE_SCHEMA",
    "SUPPORTED_ROBOT_PROFILES",
    "ALLOWED_MODES",
    "RobotStateFrame",
    "StateBridge",
    "parse_state_frame",
    "CMD_SCHEMA",
    "ALLOWED_ACTIONS",
    "TaskOrchestrator",
    "SESSION_SCHEMA",
    "audit_bridge_session",
    "ROBOT_SPECS",
    "RobotSpec",
    "RobotBackend",
    "SimPhysicsBackend",
    "UnitreeSDK2Backend",
    "create_backend",
    "BridgeHTTPServer",
    "create_bridge_server",
]
