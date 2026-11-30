// Entry point: WebSocket client + wiring between the 3D view and the panels. No game logic here.
import { createView } from "./scene3d.js";
import * as panels from "./panels.js";

const $ = (id) => document.getElementById(id);
const FAKE = new URLSearchParams(location.search).has("fake");
const view = createView($("view"));
let ws = null;
let stopFake = null;

view.onSelect((sel) => panels.select(sel));
panels.onClose(() => view.clearSelection());
$("fake-badge").hidden = !FAKE;

function onScene(scene) {
  $("scene-name").textContent = scene.name || "";
  view.loadScene(scene);
  panels.setScene(scene);
  if (FAKE) {
    stopFake?.();
    stopFake = startFake(scene);
  }
}

function onState(state) {
  $("clock").textContent = `t = ${state.t.toFixed(1)} s · ${state.speed}×${state.paused ? " · paused" : ""}`;
  view.applyState(state);
  panels.setState(state);
  panels.setMetrics(state.metrics);
  syncControls(state);
}

function connect() {
  ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  ws.onopen = () => { $("status").textContent = "Connected"; $("status").className = "badge on"; };
  ws.onclose = () => {
    $("status").textContent = "Disconnected"; $("status").className = "badge off";
    setTimeout(connect, 1000);
  };
  ws.onmessage = (e) => {
    const msg = JSON.parse(e.data);
    if (msg.type === "scene") onScene(msg.scene);
    else if (msg.type === "state") { if (!FAKE) onState(msg); }
    else if (msg.type === "log") panels.addLog(msg);
    else if (msg.type === "agent_status") { thinking = !!msg.thinking; syncThinking(); }
    else if (msg.type === "run_result") { panels.showResult(msg); if (msg.mode === "practice") panels.showPractice(msg); }
  };
}

function send(msg) {
  if (ws?.readyState !== WebSocket.OPEN) return false;
  ws.send(JSON.stringify(msg));
  return true;
}

// Simulation controls (SPEC §8 browser -> server messages). The server decides everything.
const AISLE = { id: "spill-1", rect: [8, 4, 1.5, 2] };       // aisle between R2 and R3 in the sample layout
let last = { paused: false, blocked: false };
for (const v of [1, 2, 5, 20]) {
  const b = document.createElement("button");
  b.className = "btn"; b.textContent = `${v}×`; b.dataset.speed = v;
  b.onclick = () => send({ type: "control", action: "speed", value: v });
  $("speeds").append(b, " ");
}
$("pause").onclick = () => send({ type: "control", action: last.paused ? "resume" : "pause" });
$("reset").onclick = () => send({ type: "control", action: "reset" });
$("run").onclick = () => send({ type: "run_scenario", id: $("scenario").value, mode: "live" });
$("run-greedy").onclick = () => send({ type: "run_scenario", id: $("scenario").value, mode: "live", strategy: "greedy" });
$("break").onclick = () => send({ type: "inject", event: { type: "robot_failure", robot: "bot-2" } });
$("block").onclick = () => send({ type: "inject", event: last.blocked
  ? { type: "unblock_area", id: AISLE.id } : { type: "block_area", ...AISLE } });

$("practice").onclick = () => send({ type: "run_scenario", id: $("scenario").value, mode: "practice",
  runs: Math.min(10, Math.max(1, Number($("runs").value) || 3)) });

// "Claude is thinking" badge. If the server paused the sim for the agent (state.paused_by), say so.
let thinking = false, pausedBy = null;
function syncThinking() {
  const el = $("thinking");
  el.hidden = !thinking && pausedBy !== "agent";
  el.textContent = pausedBy === "agent" ? "Claude is thinking, simulation paused" : "Claude is thinking…";
}

function syncControls(state) {
  pausedBy = state.paused_by ?? null;
  syncThinking();
  last = { paused: !!state.paused && state.paused_by !== "agent", blocked: (state.blocked || []).some((b) => b.id === AISLE.id) };
  $("pause").textContent = last.paused && pausedBy !== "agent" ? "Resume" : "Pause";
  $("block").textContent = last.blocked ? "Unblock aisle R2–R3" : "Block aisle R2–R3";
  for (const b of $("speeds").children) b.classList.toggle("active", Number(b.dataset.speed) === state.speed);
}

// ---------- Demo strip for the pitch: five numbered steps, keys 1–5. Uses only the existing messages. ----------
const ROOM_TWIN_URL = "https://claude.ai/artifact/K5vWyPLnsxwqDdiH9r5w4V";
const DEMO_COMMAND = "Bring three red boxes to packing 1";
const DEMO_NAMES = { "morning-orders": "Morning orders", "robot-breakdown": "Robot breakdown" };
const demoScenario = () => $("demo-scenario").value;

function spotlight(el) {
  if (!el || el.hidden) return false;
  el.scrollIntoView({ behavior: "smooth", block: "start" });
  el.classList.remove("flash");
  void el.offsetWidth;                       // restart the animation
  el.classList.add("flash");
  return true;
}

const DEMO_STEPS = {
  1: () => send({ type: "command", text: DEMO_COMMAND }),
  2: () => send({ type: "control", action: "speed", value: 5 })
        && send({ type: "run_scenario", id: demoScenario(), mode: "live" }),
  3: () => { panels.showResultFor(demoScenario()); return spotlight($("result")); },
  4: () => spotlight($("practice-panel")),
  5: () => !!window.open(ROOM_TWIN_URL, "_blank", "noopener") || true,
};

function demoStep(n) {
  const btn = document.querySelector(`.demo-btn[data-step="${n}"]`);
  if (!btn) return;
  const ok = DEMO_STEPS[n]();
  btn.classList.add("pressed");
  setTimeout(() => btn.classList.remove("pressed"), ok === false ? 150 : 700);
  if (ok === false && n <= 2) panels.addLog({ source: "sim", text: "not connected to the server" });
  if (ok === false && n === 3) panels.addLog({ source: "sim", text: "no results saved yet: run a scenario first" });
  if (ok === false && n === 4) panels.addLog({ source: "sim", text: "no practice runs saved yet" });
}

for (const b of document.querySelectorAll(".demo-btn")) b.onclick = () => demoStep(Number(b.dataset.step));
document.addEventListener("keydown", (e) => {
  if (e.ctrlKey || e.metaKey || e.altKey || e.repeat) return;
  if (e.target.closest?.("input, textarea, select, [contenteditable]")) return;   // typing a command
  if (/^[1-5]$/.test(e.key)) { e.preventDefault(); demoStep(Number(e.key)); }
});

function syncDemo() {
  $("demo-2-sub").textContent = `${DEMO_NAMES[demoScenario()]}, live at 5×`;
  try { localStorage.setItem("twinfloor.demo.scenario", demoScenario()); } catch { /* ignore */ }
}
try {
  const savedScenario = localStorage.getItem("twinfloor.demo.scenario");
  if (DEMO_NAMES[savedScenario]) $("demo-scenario").value = savedScenario;
} catch { /* ignore */ }
$("demo-scenario").onchange = syncDemo;
syncDemo();
$("prepare-toggle").onclick = () => {
  const open = $("prepare").hidden;
  $("prepare").hidden = !open;
  $("prepare-toggle").setAttribute("aria-expanded", String(open));
};
$("demo-baseline").onclick = () => send({ type: "control", action: "speed", value: 20 })
  && send({ type: "run_scenario", id: demoScenario(), mode: "live", strategy: "greedy" });
$("demo-reset").onclick = () => send({ type: "control", action: "reset" })
  && send({ type: "control", action: "speed", value: 1 });      // plain warehouse, 1×; saved results stay

$("demo-clear").onclick = () => panels.clearResults();

panels.restore();

$("cmd").addEventListener("submit", (e) => {
  e.preventDefault();
  const text = $("text").value.trim();
  if (!text || ws?.readyState !== WebSocket.OPEN) return;
  ws.send(JSON.stringify({ type: "command", text }));
  $("text").value = "";
});

// ?fake=1: local "state" messages at 10 Hz so the view can be built without the simulator.
// Same message shape as SPEC §8. Nothing here is real sim behaviour.
function startFake(scene) {
  const { width, length } = scene.size;
  const slots = {};
  for (const rack of scene.racks) for (const s of rack.slots) slots[s.id] = s.qty;
  const slotIds = Object.keys(slots);
  const n = scene.robots.length;
  const battery = scene.robots.map((r) => r.battery);
  const firstSku = scene.skus[0]?.id;
  let t = 0;
  const timer = setInterval(() => {
    t = Math.round((t + 0.1) * 10) / 10;
    const ticks = Math.round(t * 10);
    if (ticks % 20 === 0 && slotIds.length) {          // a slot loses one item every 2 s
      const id = slotIds[(ticks / 20) % slotIds.length];
      slots[id] = Math.max(0, slots[id] - 1);
    }
    const robots = scene.robots.map((r, i) => {
      const cx = width * (0.295 + 0.15 * (i % 5)), cz = length / 2 + (i % 2 ? 1.5 : -1.5);
      const dir = i % 2 ? -1 : 1, a = dir * (t * 0.8 + i * 1.3);
      battery[i] = Math.max(0, battery[i] - 0.0004);
      return { id: r.id, x: cx + Math.cos(a) * 0.9, z: cz + Math.sin(a) * 0.9,
               heading: a + (dir * Math.PI) / 2, status: "moving", battery: battery[i],
               carrying: i === 0 && firstSku ? { [firstSku]: 3 } : {} };
    });
    const blocked = t % 20 >= 10 ? [{ id: "fake-spill", rect: [width * 0.42, length * 0.3, 1.5, 2] }] : [];
    onState({ t, speed: 1, paused: false, robots, slots: { ...slots }, orders: [], blocked });
  }, 100);
  return () => clearInterval(timer);
}

connect();
