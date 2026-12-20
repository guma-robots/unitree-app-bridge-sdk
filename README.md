<!-- JIFUBAO_TOP_DESK:START -->
> **Direct Hardware & Engineering Desk**: WhatsApp [**`+86 199 0379 9558`**](https://wa.me/8619903799558) | [**Direct Quote & Email Desk**](https://www.lllrobots.com/en/contact.html?utm_source=github&utm_medium=readme_top_r63&utm_campaign=unitree-app-bridge-sdk) | CN `400-160-6010` / Used `400-110-1606`
> **New Unitree Export & Event Rental (EXW-DDP, custom quote)**: [**goomrobot.com Wholesale Quote**](https://goomrobot.com/en/wholesale-quote.html?utm_source=github&utm_medium=readme_top_r63&utm_campaign=unitree-app-bridge-sdk) | [**Event Rental**](https://goomrobot.com/en/services/robot-rental.html?utm_source=github&utm_medium=readme_top_r63&utm_campaign=unitree-app-bridge-sdk) *(H1-2/H2/H2-X research & static display only; stage choreography uses G1/R1)*
> **48-Pt Inspected Used Unitree Export**: [**JiFuBao (`robotandpet.com`) 48-Pt Video Inspection**](https://robotandpet.com/en/guides/48-point-video-inspection.html?utm_source=github&utm_medium=readme_top_r63&utm_campaign=unitree-app-bridge-sdk) | [**Unitree Stock Guide**](https://robotandpet.com/guides/brand-unitree.html?utm_source=github&utm_medium=readme_top_r63&utm_campaign=unitree-app-bridge-sdk)
> **Custom Dev & Shanghai Showroom**: [**Fleet Control Bridge & Showroom Nav Dev**](https://www.lllrobots.com/studio.html?utm_source=github&utm_medium=readme_top_r63&utm_campaign=unitree-app-bridge-sdk) | [**Book Shanghai Showroom Visit**](https://www.lllrobots.com/en/shanghai-showroom.html?utm_source=github&utm_medium=readme_top_r63&utm_campaign=unitree-app-bridge-sdk)

| Quick Spec | Verified Engineering Scope |
|---|---|
| **Target Hardware** | Unitree G1 / Go2 EDU / B2 *(Go2 AIR/PRO lack low-level SDK2; B2/B2-W standard IP67 != B2-Ex)* |
| **Core Stack** | WebSocket/HTTP app bridge + local safety guardrails |
| **Local Verification** | `python3 -m unittest discover -s tests` |
<!-- JIFUBAO_TOP_DESK:END -->

<div align="center">
  <h1>Unitree Unified Local HTTP &amp; WebSocket Control Bridge (<code>unitree-app-bridge-sdk</code>)</h1>
  <p><strong>Drop-in local HTTP REST, Server-Sent Events (SSE), and RFC 6455 WebSocket bridge for Unitree robots — with a built-in 50 Hz 2D physics simulator (G1 / H2-X / Go2 / As2 / B2), zero-build browser cockpit, model-specific <code>unitree_sdk2_python</code> hardware adapters (G1 / Go2 / B2), and unconditional E-stop priority.</strong></p>
  <p>
    <span>🌎 <strong>English</strong></span> |
    <a href="README_zh.md">🇨🇳 简体中文</a>
  </p>
  <p>
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache_2.0-2563EB?style=flat-square" alt="Apache-2.0 License"></a>
    <img src="https://img.shields.io/badge/Python-3.10+-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+">
    <img src="https://img.shields.io/badge/Sim-G1_%7C_H2--X_%7C_Go2_%7C_As2_%7C_B2-0F172A?style=flat-square" alt="Sim Profiles">
    <img src="https://img.shields.io/badge/SDK2_Adapters-G1_%7C_Go2_%7C_B2-16A34A?style=flat-square" alt="Verified SDK2 Adapters">
  </p>
  <p>
    <sub><strong>Systems &amp; Benchmarks:</strong> <a href="https://github.com/guma-robots/guma-robots-studio"><code>guma-robots-studio</code></a> (L0–L6 Spatial Brain + <a href="https://github.com/guma-robots/guma-robots-studio/blob/main/tools/validate_semantic_map.py"><code>validate_semantic_map.py</code></a>) &middot; <a href="https://github.com/guma-robots/guma-motion-studio"><code>guma-motion-studio</code></a> (50 Hz Orchestrator + <a href="https://github.com/guma-robots/guma-motion-studio/blob/main/tools/audit_seam_continuity.py"><code>audit_seam_continuity.py</code></a>) &middot; <a href="https://www.lllrobots.com/studio-demo/">Interactive 3D Studio Sandbox</a> &middot; <a href="https://www.lllrobots.com/en/opensource-hub.html">Open-Source Stack Benchmarks</a></sub>
  </p>
  <p>
    <a href="https://www.lllrobots.com/assets/github-media/vid_semantic_map_studio_1080p.mp4"><img src="https://www.lllrobots.com/assets/github-media/gif_semantic_map_studio.gif" width="82%" alt="Unitree Robot State and Control Bridge Demo"></a><br>
    <sub>Click the animation to watch the full 1080p MP4 clip</sub>
  </p>
</div>


<!-- R47_2026_VISUAL_HERO:START -->
<div align="center">
  <table>
    <tr>
      <td width="50%" align="center"><img src="https://www.lllrobots.com/assets/media/real_20261218_nav_avoidance_v05.webp" alt="Unitree real-time ROS 2 HTTP/WS control bridge 2026"><br><sub><strong>2026 Real Hardware Field Clip</strong> · <a href="https://www.lllrobots.com/studio-demo/?utm_source=github&utm_medium=readme_r47&utm_campaign=unitree-app-bridge-sdk">Robots Studio Sandbox</a></sub></td>
      <td width="50%" align="center"><img src="https://www.lllrobots.com/assets/media/real_20261218_fleet_choreography_sync.webp" alt="Unitree fleet WebSocket telemetry control 2026"><br><sub><strong>Export, Duty &amp; 48-Pt Used Guides</strong> · <a href="https://robotandpet.com/en/guides/eu-ce-vat-ddp-robot-import.html?utm_source=github&utm_medium=readme_r47&utm_campaign=unitree-app-bridge-sdk">EU CE/DDP Guide</a> · <a href="https://robotandpet.com/guides/faq.html?utm_source=github&utm_medium=readme_r47&utm_campaign=unitree-app-bridge-sdk">中文 FAQ</a></sub></td>
    </tr>
  </table>
  <p><strong>30-Second Quickstart:</strong> <code>git clone https://github.com/guma-robots/unitree-app-bridge-sdk.git && cd unitree-app-bridge-sdk && python3 -m unittest discover -s tests</code></p>
  <p><a href="https://www.lllrobots.com/daq-demo/?utm_source=github&utm_medium=readme_r47&utm_campaign=unitree-app-bridge-sdk"><strong>DAQ Center (No Login)</strong></a> · <a href="https://www.lllrobots.com/motion-demo/?utm_source=github&utm_medium=readme_r47&utm_campaign=unitree-app-bridge-sdk"><strong>Motion Studio Demo</strong></a> · <a href="https://www.lllrobots.com/en/contact.html?utm_source=github&utm_medium=readme_r47&utm_campaign=unitree-app-bridge-sdk"><strong>GUMA Fleet Quote</strong></a> · <a href="https://robotandpet.com/en/guides/brand-unitree.html?utm_source=github&utm_medium=readme_r47&utm_campaign=unitree-app-bridge-sdk"><strong>JiFuBao Unitree 48-Pt Guide</strong></a></p>
</div>
<!-- R47_2026_VISUAL_HERO:END -->
## ⚡ 3-Second Quickstart (Built-In Physics Simulator + Browser Cockpit)

Runs on pure Python `3.10+` standard library (`dependencies = []`, zero Node/React build step):

```bash
pip install --no-deps git+https://github.com/guma-robots/unitree-app-bridge-sdk.git@v2.0.0
unitree-bridge --backend sim --robot g1 --port 8899
```

Open **`http://127.0.0.1:8899`** in your browser for the live 2D odometry canvas, telemetry gauges, WASD / pointer controls, and one-key `Space` E-stop — or drive the robot from any script / AI agent via REST or WebSocket:

```bash
# Read live robot telemetry (mode, battery, max motor temp, pose, velocity, watchdog)
curl -s http://127.0.0.1:8899/api/v1/state

# Command planar walking velocity (clamped to 0.90x per-robot cap; auto-stops if watchdog expires)
curl -s -X POST http://127.0.0.1:8899/api/v1/cmd/walk \
  -H "Content-Type: application/json" \
  -d '{"vx": 0.45, "vy": 0.0, "vyaw": 0.2}'

# Balance stand / unconditional damping stop / unconditional latched E-stop
curl -s -X POST http://127.0.0.1:8899/api/v1/cmd/stand -d '{}'
curl -s -X POST http://127.0.0.1:8899/api/v1/cmd/damp
curl -s -X POST http://127.0.0.1:8899/api/v1/cmd/estop

# Explicitly clear a latched E-stop (bind to current estop_event_id + dual booleans)
curl -s -X POST http://127.0.0.1:8899/api/v1/cmd/clear_estop \
  -H "Content-Type: application/json" \
  -d '{"operator_confirmed": true, "fault_cleared": true, "estop_event_id": 1}'

# Live Server-Sent Events stream (10 Hz JSON frames)
curl -N http://127.0.0.1:8899/api/v1/events?hz=10
```

## 🔌 Connect to a Real Unitree EDU Robot (`--backend sdk2`)

Model-specific [`unitree_sdk2_python`](https://github.com/unitreerobotics/unitree_sdk2_python) adapters are implemented for **Unitree G1** (`rt/lowstate` + `rt/lf/bmsstate` + `g1.loco.LocoClient`), **Go2** (`rt/lowstate` + `rt/sportmodestate` + `go2.sport.SportClient`), and **B2** (`rt/lowstate` + `rt/sportmodestate` + `b2.sport.SportClient`) on Linux over wired Ethernet (requires an **EDU** tier robot; `H2-X` and `As2` are supported in `--backend sim`).

All `--backend sdk2` sessions enforce **Bearer token authentication** (pass `--auth-token <secret>` or copy the auto-generated session token printed to `stderr`) and start in **read-only telemetry mode** by default:

```bash
# Default safe mode: read-only telemetry (walk/stand blocked; authenticated E-stop & damp ALWAYS active)
unitree-bridge --backend sdk2 --robot g1 --iface eth0 --port 8899

# Enable LocoClient (G1) or SportClient (Go2 / B2) motion commands explicitly:
unitree-bridge --backend sdk2 --robot go2 --iface eth0 --allow-motion --safety-scale 0.90
```

## 📡 API &amp; Security Reference

| Method &amp; Path | Purpose | Safety &amp; Access Controls |
| --- | --- | --- |
| `GET /` | Built-in HTML5 real-time control &amp; telemetry cockpit | Localhost `127.0.0.1` default, `X-Frame-Options: DENY`, strict CSP, zero CDN |
| `GET /api/v1/health` | Backend status, robot profile, `auth_required`, velocity caps | Host header validated |
| `GET /api/v1/state` | Normalized state (`commanded_mode`, `observed_mode`, `telemetry_age_ms`, `pose`, `velocity`, `estop_event_id`, `trail`) | Bearer auth enforced on SDK2 / non-loopback |
| `GET /api/v1/events` | Server-Sent Events (`text/event-stream`, `?hz=1..20`) | Bounded connections &amp; write timeouts |
| `GET /ws` | RFC 6455 WebSocket (`state` push + JSON commands) | Validates `Origin`, `Version: 13`, masking, fragmentation, UTF-8, rate limit |
| `GET /openapi.json` | OpenAPI 3.1 schema for AI agents &amp; tool callers | Always available on allowed Host |
| `POST /api/v1/cmd/walk` | Velocity command (`vx`, `vy`, `vyaw`) | `0.90x` cap, watchdog, fresh telemetry &amp; fault checks |
| `POST /api/v1/cmd/stand` | Balance stand (`BalanceStand(0)` on G1 / `BalanceStand()` on Go2 &amp; B2) | Blocked on E-stop/fault/read-only |
| `POST /api/v1/cmd/damp` | Damping stop (`Damp` + `StopMove`) | **Immediate header-time dispatch — never gated** for authorized callers |
| `POST /api/v1/cmd/estop` | Latched emergency stop (`Damp` + `StopMove`) | **Immediate header-time dispatch — latches software E-stop even if RPC fails** |
| `POST /api/v1/cmd/clear_estop` | Clear E-stop latch to `idle` | Requires `operator_confirmed: true`, `fault_cleared: true`, fresh telemetry &amp; matching `estop_event_id` |

## 🛠️ Offline Session Audit &amp; Development

All `v1.x` offline CLI tools remain available under `unitree-app-bridge`:

```bash
unitree-app-bridge validate-state --state examples/sample_robot_state_v1.json
unitree-app-bridge audit-session --session examples/synthetic_bridge_session_v1.json --strict
unitree-app-bridge simulate-bridge
unitree-app-bridge serve --backend sim --port 8899

# Run full unit + localhost HTTP/SSE/WebSocket integration test suite
python3 -IB -m unittest discover -s tests -v
```

## ⚠️ Hardware Safety Note

- Bundled velocity envelopes are conservative synthetic defaults; verify official Unitree SKU datasheets, EDU SDK2 tier eligibility, `unitree_mujoco` simulation, a wired hardware E-stop, and a load-rated overhead gantry before commanding real hardware with `--backend sdk2 --allow-motion`.

## License &amp; Maintainer

Released under the [Apache-2.0 License](LICENSE) (see [NOTICE](NOTICE) and [COMMERCIAL_LICENSE.md](COMMERCIAL_LICENSE.md)). Maintained by [GUMA Robots](https://www.lllrobots.com/en/opensource-hub.html) (`上海鼓马机器人有限公司`).

<!-- GUMA-DOCS-CROSSLINK:BEGIN -->
## Field Troubleshooting & Open-Source Companion Docs

- **G1 EDU SDK2 DDS Timeout & Silent `rt/lowstate` Fixes**: https://guma-robots.github.io/docs/g1-edu-sdk2-dds-timeout/
- **Go2 Wi-Fi/AP vs Wired Ethernet SDK2 Routing Conflicts**: https://guma-robots.github.io/docs/go2-wifi-ap-vs-ethernet-sdk2/
- **ROS 2 & CycloneDDS 6-Trap Error Reference**: https://guma-robots.github.io/docs/cyclonedds-errors/
- **48-Point Pre-Owned Unitree Inspection (`NJ-01..NJ-48`)**: https://guma-robots.github.io/docs/48-point-used-inspection/
- **Interactive Developer Hub**: https://guma-robots.github.io/
- **Hugging Face Sim2Real Preflight Bench**: https://huggingface.co/datasets/zbr/unitree-sim2real-preflight-bench
- **Hardware Quote / Lab Support**: https://www.lllrobots.com/en/contact.html?utm_source=github&utm_medium=readme_crosslink&utm_campaign=unitree-app-bridge-sdk
<!-- GUMA-DOCS-CROSSLINK:END -->
