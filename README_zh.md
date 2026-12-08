<div align="center">
  <h1>宇树全系统一本地 HTTP / WebSocket 控制与遥测桥（<code>unitree-app-bridge-sdk</code>）</h1>
  <p><strong>开箱即用的宇树机器人本地 HTTP REST、SSE 与 RFC 6455 WebSocket 桥接服务：内置 50 Hz 2D 物理仿真后端（G1 / H2-X / Go2 / As2 / B2）、免编译实时浏览器驾驶舱、分机型 <code>unitree_sdk2_python</code> 真机适配（G1 / Go2 / B2）与无条件急停免闸机制。</strong></p>
  <p>
    <a href="README.md">🌎 English</a> |
    <span>🇨🇳 <strong>简体中文</strong></span>
  </p>
  <p>
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache_2.0-2563EB?style=flat-square" alt="Apache-2.0 协议"></a>
    <img src="https://img.shields.io/badge/Python-3.10+-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+">
    <img src="https://img.shields.io/badge/Sim-G1_%7C_H2--X_%7C_Go2_%7C_As2_%7C_B2-0F172A?style=flat-square" alt="仿真支持机型">
    <img src="https://img.shields.io/badge/SDK2-G1_%7C_Go2_%7C_B2-16A34A?style=flat-square" alt="真机 SDK2 适配">
  </p>
  <p>
    <a href="https://www.lllrobots.com/assets/github-media/vid_semantic_map_studio_1080p.mp4"><img src="https://www.lllrobots.com/assets/github-media/gif_semantic_map_studio.gif" width="82%" alt="宇树机器人状态与控制桥演示"></a><br>
    <sub>点击动图观看完整 1080P MP4 实拍视频</sub>
  </p>
</div>

## ⚡ 3 秒极速运行（内置物理仿真 + 实时浏览器驾驶舱）

纯 Python `3.10+` 标准库零重依赖（`dependencies = []`，无需 Node / React 编译）：

```bash
pip install --no-deps git+https://github.com/guma-robots/unitree-app-bridge-sdk.git@v2.0.0
unitree-bridge --backend sim --robot g1 --port 8899
```

打开浏览器访问 **`http://127.0.0.1:8899`** 即可实时查看 2D 里程计轨迹画布、电量/电机温度/速度遥测，并用 WASD、方向按钮或空格键（急停）直接操控；也支持任意脚本或 AI Agent 通过 REST / SSE / WebSocket 调用：

```bash
# 查询实时遥测状态
curl -s http://127.0.0.1:8899/api/v1/state

# 下发平面行走速度（按 0.90x 限幅，超时未续发自动看门狗刹停回站立）
curl -s -X POST http://127.0.0.1:8899/api/v1/cmd/walk \
  -H "Content-Type: application/json" \
  -d '{"vx": 0.45, "vy": 0.0, "vyaw": 0.2}'

# 站立 / 无条件阻尼保护 / 无条件锁存急停（收到请求头即刻执行，不等待 Body）
curl -s -X POST http://127.0.0.1:8899/api/v1/cmd/stand -d '{}'
curl -s -X POST http://127.0.0.1:8899/api/v1/cmd/damp
curl -s -X POST http://127.0.0.1:8899/api/v1/cmd/estop

# 绑定当前 estop_event_id 与双布尔确认解除急停锁存
curl -s -X POST http://127.0.0.1:8899/api/v1/cmd/clear_estop \
  -H "Content-Type: application/json" \
  -d '{"operator_confirmed": true, "fault_cleared": true, "estop_event_id": 1}'
```

## 🔌 连接真实宇树 EDU 机器人（`--backend sdk2`）

已按官方 [`unitree_sdk2_python`](https://github.com/unitreerobotics/unitree_sdk2_python) 规范实装分机型真机适配器：**Unitree G1**（`rt/lowstate` + `rt/lf/bmsstate` + `g1.loco.LocoClient`）、**Go2**（`go2.sport.SportClient`）与 **B2**（`b2.sport.SportClient`），需在 Linux 有线网口直连 EDU 机型（`H2-X` 与 `As2` 请使用 `--backend sim`）。所有 `--backend sdk2` 会话强制开启 **Bearer Token 鉴权**，默认以安全只读模式启动：

```bash
# 默认安全只读模式（自动生成会话 Bearer Token 打印到 stderr；鉴权后的急停与阻尼保护始终生效）
unitree-bridge --backend sdk2 --robot g1 --iface eth0 --port 8899

# 显式开启 LocoClient（G1）或 SportClient（Go2 / B2）运动控制：
unitree-bridge --backend sdk2 --robot go2 --iface eth0 --allow-motion --safety-scale 0.90
```

## 🛠️ 离线校验与本地测试

```bash
unitree-app-bridge validate-state --state examples/sample_robot_state_v1.json
unitree-app-bridge audit-session --session examples/synthetic_bridge_session_v1.json --strict
unitree-app-bridge simulate-bridge
python3 -IB -m unittest discover -s tests -v
```

## ⚠️ 硬件安全提示

- 内置速度上限为保守合成默认值；在真机启用 `--backend sdk2 --allow-motion` 前，请核对宇树官方 SKU 手册与 EDU 权限，完成仿真演练并配备硬件急停开关与人形龙门吊架。

## 开源协议与维护方

本项目基于 [Apache-2.0 协议](LICENSE) 开源（详见 [NOTICE](NOTICE) 与 [COMMERCIAL_LICENSE.md](COMMERCIAL_LICENSE.md)），由 [上海鼓马机器人有限公司（GUMA Robots）](https://www.lllrobots.com/opensource-hub.html) 工程团队维护。
