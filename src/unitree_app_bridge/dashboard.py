"""Self-contained zero-CDN HTML5 real-time browser control & telemetry cockpit for unitree-bridge."""

from __future__ import annotations

DASHBOARD_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Unitree Bridge — Real-Time Control & Telemetry Cockpit</title>
<style>
  :root {
    --bg: #0b1120; --panel: #111827; --border: #1f2937;
    --text: #e5e7eb; --muted: #9ca3af; --accent: #38bdf8;
    --green: #22c55e; --amber: #f59e0b; --red: #ef4444;
  }
  * { box-sizing: border-box; }
  body { margin: 0; font-family: ui-sans-serif, system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--text); }
  header { display: flex; justify-content: space-between; align-items: center; padding: 14px 20px; border-bottom: 1px solid var(--border); background: #0f172a; flex-wrap: wrap; gap: 10px; }
  header h1 { margin: 0; font-size: 18px; letter-spacing: 0.2px; }
  .pill { display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px; border-radius: 999px; font-size: 12px; font-weight: 600; background: #1e293b; border: 1px solid var(--border); }
  .pill.ok { color: var(--green); border-color: #166534; }
  .pill.warn { color: var(--amber); border-color: #92400e; }
  .pill.err { color: var(--red); border-color: #991b1b; }
  main { display: grid; grid-template-columns: 1.35fr 1fr; gap: 16px; padding: 16px 20px; max-width: 1320px; margin: 0 auto; }
  @media (max-width: 920px) { main { grid-template-columns: 1fr; } }
  .card { background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 14px 16px; }
  .card h2 { margin: 0 0 12px 0; font-size: 13px; text-transform: uppercase; letter-spacing: 0.8px; color: var(--muted); }
  .kpis { display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-bottom: 14px; }
  .kpi { background: #0f172a; border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; }
  .kpi .label { font-size: 11px; color: var(--muted); }
  .kpi .val { font-size: 20px; font-weight: 700; margin-top: 2px; font-variant-numeric: tabular-nums; }
  canvas { width: 100%; height: 340px; background: #020617; border: 1px solid var(--border); border-radius: 8px; display: block; }
  .pad { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; max-width: 280px; margin: 10px auto; }
  button { cursor: pointer; border: 1px solid var(--border); border-radius: 8px; padding: 11px 12px; font-size: 13px; font-weight: 600; background: #1e293b; color: var(--text); transition: background 0.12s; }
  button:hover { background: #334155; }
  button.primary { background: #0369a1; border-color: #0284c7; }
  button.primary:hover { background: #0284c7; }
  button.estop { background: #b91c1c; border-color: #ef4444; color: #fff; width: 100%; padding: 14px; font-size: 15px; letter-spacing: 0.5px; }
  button.estop:hover { background: #dc2626; }
  button.damp { background: #92400e; border-color: #f59e0b; color: #fff; }
  .row { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 10px; }
  .sliders { display: grid; gap: 8px; margin: 12px 0; font-size: 12px; }
  .sliders label { display: flex; justify-content: space-between; align-items: center; gap: 10px; }
  .sliders input[type=range] { flex: 1; }
  .auth-bar { display: flex; gap: 6px; margin-bottom: 10px; }
  .auth-bar input { flex: 1; background: #020617; color: var(--text); border: 1px solid var(--border); border-radius: 6px; padding: 6px 10px; font-size: 12px; }
  pre { margin: 0; background: #020617; border: 1px solid var(--border); border-radius: 8px; padding: 10px; font-size: 11.5px; max-height: 180px; overflow: auto; color: #93c5fd; }
  .hint { font-size: 12px; color: var(--muted); margin-top: 8px; }
</style>
</head>
<body>
<header>
  <h1>🤖 Unitree Bridge <span style="color:#38bdf8;font-weight:500;">v2.0</span></h1>
  <div style="display:flex;gap:8px;align-items:center;">
    <span id="pill-backend" class="pill">backend: ...</span>
    <span id="pill-link" class="pill warn">connecting...</span>
    <span id="pill-mode" class="pill">mode: ...</span>
  </div>
</header>
<main>
  <section class="card">
    <h2>Live 2D Odometry &amp; Trajectory</h2>
    <div class="kpis">
      <div class="kpi"><div class="label">Velocity (vx / wy)</div><div id="kpi-vel" class="val">0.00 / 0.00</div></div>
      <div class="kpi"><div class="label">Battery SoC</div><div id="kpi-bat" class="val">--%</div></div>
      <div class="kpi"><div class="label">Max Motor Temp</div><div id="kpi-temp" class="val">-- °C</div></div>
      <div class="kpi"><div class="label">Watchdog Rem</div><div id="kpi-wd" class="val">-- ms</div></div>
    </div>
    <canvas id="arena" width="700" height="340"></canvas>
    <div class="hint">Keys: <strong>W/S</strong> forward/back · <strong>A/D</strong> yaw left/right · <strong>Q/E</strong> strafe · <strong>Space</strong> E-STOP · REST: <code>/api/v1/state</code> · SSE: <code>/api/v1/events</code> · WS: <code>/ws</code> · <a href="/openapi.json" style="color:#38bdf8;">OpenAPI</a></div>
  </section>

  <section class="card">
    <h2>Safety-Gated Controls</h2>
    <div id="auth-wrap" class="auth-bar" style="display:none;">
      <input id="tok-input" type="password" placeholder="Paste Bearer token (required for SDK2 / non-loopback)">
      <button onclick="applyToken()">Connect</button>
    </div>
    <button class="estop" onclick="triggerStop('estop')">⛔ EMERGENCY STOP (Space)</button>
    <div class="row">
      <button class="primary" style="flex:1" onclick="stopHold();sendCmd('stand')">Balance Stand</button>
      <button class="damp" style="flex:1" onclick="triggerStop('damp')">Damp Stop</button>
      <button style="flex:1" onclick="sendClear()">Clear E-Stop</button>
    </div>

    <div class="sliders">
      <label>Linear Speed (m/s) <input id="sp-lin" type="range" min="0.1" max="1.0" step="0.05" value="0.45"><span id="sp-lin-v">0.45</span></label>
      <label>Yaw Speed (rad/s) <input id="sp-yaw" type="range" min="0.1" max="1.2" step="0.05" value="0.50"><span id="sp-yaw-v">0.50</span></label>
    </div>

    <div class="pad">
      <button onpointerdown="holdWalk(0,0.3,0)" onpointerup="stopHold()" onpointercancel="stopHold()" onpointerleave="stopHold()">↖ Strafe L</button>
      <button class="primary" onpointerdown="holdWalk(1,0,0)" onpointerup="stopHold()" onpointercancel="stopHold()" onpointerleave="stopHold()">▲ Forward</button>
      <button onpointerdown="holdWalk(0,-0.3,0)" onpointerup="stopHold()" onpointercancel="stopHold()" onpointerleave="stopHold()">↗ Strafe R</button>
      <button onpointerdown="holdWalk(0,0,1)" onpointerup="stopHold()" onpointercancel="stopHold()" onpointerleave="stopHold()">↺ Turn L</button>
      <button class="damp" onclick="triggerStop('damp')">■ Damp</button>
      <button onpointerdown="holdWalk(0,0,-1)" onpointerup="stopHold()" onpointercancel="stopHold()" onpointerleave="stopHold()">↻ Turn R</button>
      <div></div>
      <button onpointerdown="holdWalk(-1,0,0)" onpointerup="stopHold()" onpointercancel="stopHold()" onpointerleave="stopHold()">▼ Back</button>
      <div></div>
    </div>

    <h2 style="margin-top:14px;">Live Command &amp; Telemetry Log</h2>
    <pre id="log">Waiting for telemetry stream...</pre>
  </section>
</main>
<script>
const canvas = document.getElementById('arena');
const ctx = canvas.getContext('2d');
const logEl = document.getElementById('log');
let ws = null;
let es = null;
let holdTimer = null;
let lastEstopEventId = 0;
let bearerToken = '';
const logs = [];

function addLog(msg) {
  logs.unshift(new Date().toISOString().slice(11, 23) + ' ' + msg);
  if (logs.length > 24) logs.pop();
  logEl.textContent = logs.join('\n');
}

document.getElementById('sp-lin').oninput = e => document.getElementById('sp-lin-v').textContent = (+e.target.value).toFixed(2);
document.getElementById('sp-yaw').oninput = e => document.getElementById('sp-yaw-v').textContent = (+e.target.value).toFixed(2);

function authHeaders() {
  const h = {'Content-Type': 'application/json'};
  if (bearerToken) h['Authorization'] = 'Bearer ' + bearerToken;
  return h;
}

function drawArena(st) {
  const w = canvas.width, h = canvas.height;
  ctx.clearRect(0, 0, w, h);
  const scale = 42;
  const cx = w / 2, cy = h / 2;
  ctx.strokeStyle = '#1e293b'; ctx.lineWidth = 1;
  for (let gx = -10; gx <= 10; gx++) {
    ctx.beginPath(); ctx.moveTo(cx + gx * scale, 0); ctx.lineTo(cx + gx * scale, h); ctx.stroke();
  }
  for (let gy = -6; gy <= 6; gy++) {
    ctx.beginPath(); ctx.moveTo(0, cy + gy * scale); ctx.lineTo(w, cy + gy * scale); ctx.stroke();
  }
  const trail = st.trail || [];
  if (trail.length > 1) {
    ctx.strokeStyle = '#38bdf8'; ctx.lineWidth = 2;
    ctx.beginPath();
    trail.forEach((p, i) => {
      const px = cx + p.x * scale, py = cy - p.y * scale;
      if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
    });
    ctx.stroke();
  }
  const pose = st.pose || {x: 0, y: 0, yaw: 0};
  const rx = cx + pose.x * scale, ry = cy - pose.y * scale;
  ctx.save();
  ctx.translate(rx, ry);
  ctx.rotate(-pose.yaw);
  ctx.fillStyle = st.estop_latched ? '#ef4444' : (st.mode === 'walk' ? '#22c55e' : '#38bdf8');
  ctx.beginPath(); ctx.arc(0, 0, 10, 0, Math.PI * 2); ctx.fill();
  ctx.strokeStyle = '#ffffff'; ctx.lineWidth = 2.5;
  ctx.beginPath(); ctx.moveTo(0, 0); ctx.lineTo(18, 0); ctx.stroke();
  ctx.restore();
}

function renderState(st) {
  if (!st || !st.robot) return;
  if (typeof st.estop_event_id === 'number') lastEstopEventId = st.estop_event_id;
  document.getElementById('pill-backend').textContent = `${st.backend} · ${st.robot}`;
  const modePill = document.getElementById('pill-mode');
  modePill.textContent = `mode: ${st.mode}${st.estop_latched ? ' (LATCHED #' + lastEstopEventId + ')' : ''}`;
  modePill.className = 'pill ' + (st.estop_latched ? 'err' : (st.mode === 'walk' ? 'ok' : 'warn'));
  const vel = st.velocity || {vx: 0, vy: 0, vyaw: 0};
  document.getElementById('kpi-vel').textContent = `${vel.vx.toFixed(2)} / ${vel.vyaw.toFixed(2)}`;
  document.getElementById('kpi-bat').textContent = `${(+st.battery_soc_pct).toFixed(1)}%`;
  document.getElementById('kpi-temp').textContent = `${(+st.max_motor_temp_c).toFixed(1)} °C`;
  document.getElementById('kpi-wd').textContent = st.watchdog_remaining_ms == null ? 'idle' : `${st.watchdog_remaining_ms} ms`;
  drawArena(st);
}

async function postJson(url, body) {
  try {
    const r = await fetch(url, {method: 'POST', headers: authHeaders(), body: JSON.stringify(body || {})});
    const d = await r.json();
    addLog(`POST ${url} -> ${r.status} ${d.status || ''}`);
    if (!r.ok) {
      const linkPill = document.getElementById('pill-link');
      if (url.endsWith('/estop') || url.endsWith('/damp')) {
        linkPill.textContent = 'STOP ACK FAILED!';
        linkPill.className = 'pill err';
      }
    }
    return {ok: r.ok, data: d};
  } catch (e) {
    addLog(`ERR ${url}: ${e}`);
    if (url.endsWith('/estop') || url.endsWith('/damp')) {
      const linkPill = document.getElementById('pill-link');
      linkPill.textContent = 'STOP UNREACHABLE!';
      linkPill.className = 'pill err';
    }
    return {ok: false, data: null};
  }
}

function stopHold() {
  if (holdTimer) { clearInterval(holdTimer); holdTimer = null; }
}

// H7: Always cancel motion holds AND dispatch stop directly via HTTP so stop never silently blocks behind WS
async function triggerStop(kind) {
  stopHold();
  await postJson(`/api/v1/cmd/${kind}`, {});
}

function sendCmd(name, payload) {
  if (name === 'estop' || name === 'damp') {
    triggerStop(name);
    return;
  }
  if (ws && ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify({cmd: name, ...(payload || {})}));
    return;
  }
  postJson(`/api/v1/cmd/${name}`, payload || {});
}

function sendClear() {
  stopHold();
  postJson('/api/v1/cmd/clear_estop', {
    operator_confirmed: true,
    fault_cleared: true,
    estop_event_id: lastEstopEventId,
  });
}

function holdWalk(sx, sy, sw) {
  stopHold();
  const fire = () => {
    const lin = +document.getElementById('sp-lin').value;
    const yaw = +document.getElementById('sp-yaw').value;
    sendCmd('walk', {vx: sx * lin, vy: sy * lin, vyaw: sw * yaw});
  };
  fire();
  holdTimer = setInterval(fire, 150);
}

function connectStream() {
  if (ws) { try { ws.close(); } catch (_) {} ws = null; }
  if (es) { try { es.close(); } catch (_) {} es = null; }
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
  const q = bearerToken ? ('?token=' + encodeURIComponent(bearerToken)) : '';
  const linkPill = document.getElementById('pill-link');
  try {
    ws = new WebSocket(`${proto}//${location.host}/ws${q}`);
    ws.onopen = () => { linkPill.textContent = 'WS connected'; linkPill.className = 'pill ok'; addLog('WebSocket /ws connected'); };
    ws.onmessage = ev => {
      const msg = JSON.parse(ev.data);
      if (msg.type === 'state') renderState(msg.data);
      else if (msg.type === 'ack') addLog(`WS ack -> ${msg.data.status || ''}`);
    };
    ws.onerror = () => { stopHold(); };
    ws.onclose = () => {
      stopHold();
      linkPill.textContent = 'SSE fallback'; linkPill.className = 'pill warn';
      es = new EventSource(`/api/v1/events${q}`);
      es.onmessage = ev => renderState(JSON.parse(ev.data));
      es.onerror = () => { stopHold(); linkPill.textContent = 'disconnected'; linkPill.className = 'pill err'; };
    };
  } catch (e) {
    stopHold();
    es = new EventSource(`/api/v1/events${q}`);
    es.onmessage = ev => renderState(JSON.parse(ev.data));
  }
}

function applyToken() {
  bearerToken = (document.getElementById('tok-input').value || '').trim();
  connectStream();
}

async function boot() {
  try {
    const r = await fetch('/api/v1/health');
    const h = await r.json();
    if (h.auth_required) {
      document.getElementById('auth-wrap').style.display = 'flex';
      addLog('Auth token required — paste session Bearer token above to connect.');
      return;
    }
  } catch (e) {
    addLog('Health check failed: ' + e);
  }
  connectStream();
}

// H7: Cancel holds on focus loss, tab hidden, Escape, or keyup
window.addEventListener('blur', () => stopHold());
document.addEventListener('visibilitychange', () => { if (document.hidden) stopHold(); });
window.addEventListener('keydown', e => {
  if (e.target && e.target.tagName === 'INPUT') return;
  if (e.repeat) return;
  if (e.code === 'Space') { e.preventDefault(); triggerStop('estop'); return; }
  if (e.key === 'w' || e.key === 'W' || e.key === 'ArrowUp') holdWalk(1, 0, 0);
  else if (e.key === 's' || e.key === 'S' || e.key === 'ArrowDown') holdWalk(-1, 0, 0);
  else if (e.key === 'a' || e.key === 'A' || e.key === 'ArrowLeft') holdWalk(0, 0, 1);
  else if (e.key === 'd' || e.key === 'D' || e.key === 'ArrowRight') holdWalk(0, 0, -1);
  else if (e.key === 'q' || e.key === 'Q') holdWalk(0, 0.5, 0);
  else if (e.key === 'e' || e.key === 'E') holdWalk(0, -0.5, 0);
});
window.addEventListener('keyup', () => stopHold());
boot();
</script>
</body>
</html>
"""
