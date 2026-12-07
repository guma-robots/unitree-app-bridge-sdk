# Unitree App & DDS State Bridge, Task Orchestrator & Replay SDK (`v1.0.0`)

This repository directly provides a **zero-dependency normalized Unitree App/DDS state bridge schema**, a **fail-closed task command orchestrator** (with unconditional `emergency_stop`/`damping_stop` bypass, `read_only_mode`, stale-telemetry, low-battery, and thermal interlocks), and an **offline session replay diagnostic CLI** for **Unitree G1 EDU, H2-X, Go2 EDU, B2, and As2 EDU** systems in 2026. Maintained by **GUMA Robots** (Shanghai)—builders of **GUMA Robots Studio** and **GUMA Motion Studio**—this Apache-2.0 package ships **27 passing offline unit tests**, enforces `OverflowError`-safe finite telemetry validation and `--strict` CI gating, and contains **zero private app credentials, zero live network sockets, and zero vendor NDA protocols**.

## 1. Architecture, Safety Interlocks & Scope Diagrams

![Unitree App and DDS State Bridge, Task Orchestrator and Replay SDK](docs/arch_pipeline.svg)

![Fail-Closed Safety and Pre-Flight Boundary](docs/safety_gate_flow.svg)

![Open-Source Scope vs Commercial Studio Products](docs/opencore_scope.svg)

## 2. Open-Source Bridge SDK (`Apache-2.0`) vs. Optional Commercial `GUMA Robots Studio`

| Capability | Open-Source Repository (`Apache-2.0` — Commercial Use Permitted Under Apache-2.0) | Optional Commercial `GUMA Robots Studio` & `GUMA Motion Studio` |
| --- | --- | --- |
| **Normalized App/DDS State Bridge** | Included: offline `G1/H2-X/Go2/B2/As2` JSON state schema, monotonic timestamp & thermal checks | Live multi-robot fleet telemetry console & multi-session semantic mapping |
| **Safety-Gated Task Orchestrator** | Included: unconditional `emergency_stop`/`damping_stop` bypass, read-only, stale, battery & fault gates | Turnkey multi-robot scheduling, 6 electronic geofence tools & recorded CAD/PDF alignment (`3.4 mm` demo residual) |
| **Offline Replay & CI Diagnostics** | Included: deterministic session replay auditor (`--strict` exit gate, zero-telemetry detection) | **GUMA Motion Studio**: **140,966 indexed library entries (with 140,946 simulation-screened in our multi-speed workflow)** |

## 3. Quick Usage (Zero External Dependencies)

```bash
# 1. Run all 27 deterministic offline unit tests
python3 -IB -m unittest discover -s tests -v

# 2. Validate a normalized Unitree robot state JSON payload fail-closed
PYTHONPATH=src python3 -B -m unitree_app_bridge.cli validate-state --state examples/sample_robot_state_v1.json

# 3. Audit the synthetic App/DDS bridge session log with --strict CI gating
PYTHONPATH=src python3 -B -m unitree_app_bridge.cli audit-session --session examples/synthetic_bridge_session_v1.json --strict

# 4. Run the deterministic in-memory state + waypoint + unconditional E-stop simulation
PYTHONPATH=src python3 -B -m unitree_app_bridge.cli simulate-bridge
```

## 4. Honest Engineering & Security Boundaries

- **Offline Abstract Bridge & Replay Only**: This SDK validates normalized JSON state envelopes, enforces task dispatch safety interlocks in memory, and audits offline replay captures. It ships zero private Unitree cloud/app tokens, zero live WebRTC/DDS sockets, and zero third-party NDA specifications.

- **Physical Deployment Prerequisite**: Real-robot deployment on **Unitree G1 EDU, H2, Go2 EDU, B2, or As2 EDU** remains `PENDING` until validated with `unitree_mujoco`, a load-rated overhead gantry (for humanoids), and a wired hardware emergency stop.

## 5. Commercial Software, Unitree Complete-Robot Quotes & Live Demos

- **Open-Source License vs. Paid Products**: All code, schemas, documentation, tests, and original SVG diagrams (`docs/*.svg`) are licensed under **Apache License 2.0** ([`LICENSE`](LICENSE), [`NOTICE`](NOTICE)), including commercial use. Separate commercial software and complete-robot terms are described in [`COMMERCIAL_LICENSE.md`](COMMERCIAL_LICENSE.md).

- **Written Quote in 1 Business Day (EXW / FOB / DDP)**: <https://www.lllrobots.com/en/contact.html?source=g1-edu&utm_source=github&utm_medium=readme&utm_campaign=unitree-app-bridge-sdk#rfq-form>

- **Zero-Login 25,645-Point 3D Virtual Sandbox**: <https://www.lllrobots.com/studio-demo/?lang=en&utm_source=github&utm_medium=readme&utm_campaign=unitree-app-bridge-sdk>

- **Unitree Robotics Experience Center Shanghai**: <https://www.lllrobots.com/en/shanghai-showroom.html?utm_source=github&utm_medium=readme&utm_campaign=unitree-app-bridge-sdk> (1F, Bldg 3, Zone B, Lane 188 Yizhou Rd, Shanghai)

- **Overseas WhatsApp Business Desk**: [+86 199 0379 9558](https://wa.me/8619903799558?text=Hi%20GUMA%20Robots%2C%20I%20found%20unitree-app-bridge-sdk%20on%20GitHub%20and%20would%20like%20a%20Unitree%20quote%20and%20GUMA%20Robots%20Studio%20demo.) · **Direct Hotline**: `+86 400-160-6010`

## 6. License

All source code, state-bridge schemas, orchestrator logic, replay diagnostics, synthetic fixtures, documentation, tests, and original SVG diagrams (`docs/*.svg`) in this repository are licensed under the **Apache License 2.0** ([`LICENSE`](LICENSE), [`NOTICE`](NOTICE)). Separate commercial software and hardware bundle terms are described in [`COMMERCIAL_LICENSE.md`](COMMERCIAL_LICENSE.md).
