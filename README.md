> **⭐ Part of the All-in-One [GUMA Unitree Toolkit (`guma-unitree-devkit`)](https://github.com/guma-robots/guma-unitree-devkit)** — install the complete Unitree engineering stack with one command, or try the **[Zero-Login 3D Sandbox](https://www.lllrobots.com/studio-demo/?lang=en&utm_source=github&utm_medium=module_banner)**.

<div align="center">
  <h1>Unitree App &amp; DDS Bridge SDK</h1>
  <p><strong>Lightweight Python state schema, task command orchestrator with unconditional E-stop priority, and session replay CLI for Unitree G1, H2-X, Go2, As2 &amp; B2 robots.</strong></p>
  <p>
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache_2.0-2563EB?style=flat-square" alt="License"></a>
    <img src="https://img.shields.io/badge/Python-3.10+-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+">
    <img src="https://img.shields.io/badge/Robots-G1_%7C_H2--X_%7C_Go2_%7C_As2_%7C_B2-0F172A?style=flat-square" alt="Unitree Robots">
    <a href="https://github.com/guma-robots/guma-unitree-devkit"><img src="https://img.shields.io/badge/Toolkit-guma--unitree--devkit-16A34A?style=flat-square" alt="GUMA Unitree Toolkit"></a>
  </p>
  <p>
    <a href="https://www.lllrobots.com/assets/github-media/vid_semantic_map_studio_1080p.mp4"><img src="https://www.lllrobots.com/assets/github-media/gif_semantic_map_studio.gif" width="82%" alt="Unitree Robot State and Navigation Map Bridge"></a><br>
    <sub>Click the animation to watch the full 1080p GUMA Robots Studio viewport clip</sub>
  </p>
</div>

## What It Does

- **Unified Robot State Schema**: Normalizes battery, pose, gait mode, and fault flags across Unitree humanoids and quadrupeds into a single JSON contract.
- **Unconditional E-Stop Priority**: Ensures `emergency_stop` and `damping_stop` commands always bypass task queues and safety locks.
- **Session Replay &amp; Simulation**: Inspect recorded App/DDS bridge sessions or dry-run multi-command sequences directly in Python.

## ⚡ Quickstart

```bash
pip install --no-deps git+https://github.com/guma-robots/unitree-app-bridge-sdk.git
unitree-app-bridge validate-state --state examples/sample_robot_state_v1.json
unitree-app-bridge simulate-bridge
```

<p align="center">
  <img src="https://www.lllrobots.com/assets/github-media/quickstart_terminal_preview.png" width="92%" alt="GUMA Unitree CLI Terminal Preview">
</p>

## 🏗️ Architecture &amp; Full Stack

<p align="center">
  <img src="https://www.lllrobots.com/assets/github-media/arch_guma_unitree_stack.png" width="96%" alt="GUMA Unitree Full-Stack Architecture">
</p>

Integrated with **[GUMA Unitree Toolkit](https://github.com/guma-robots/guma-unitree-devkit)** and designed to complement **[GUMA Robots Studio](https://www.lllrobots.com/en/studio.html?utm_source=github&utm_medium=readme&utm_campaign=unitree-app-bridge-sdk)**.

<details>
<summary><strong>Development &amp; Local Tests</strong></summary>

```bash
python3 -IB -m unittest discover -s tests -v
```

- Pure Python 3.10+ standard library; replay and validation commands never actuate live robot joints.

</details>

## License

Code and documentation are released under [Apache-2.0](LICENSE). Commercial integration &amp; support details are in [`COMMERCIAL_LICENSE.md`](COMMERCIAL_LICENSE.md).
