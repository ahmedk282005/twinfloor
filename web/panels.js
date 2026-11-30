// Side panels and the info card. Pure display: everything comes from "scene", "state" and "log".
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

let scene = null;
let state = null;
let selected = null;      // {kind: "robot" | "slot", id} or null
let slotIndex = {};       // slot id -> {slot, rack}
let skuIndex = {};        // sku id -> sku
let closeCb = () => {};
export function onClose(cb) { closeCb = cb; }

export function setScene(s) {
  scene = s;
  slotIndex = {};
  skuIndex = Object.fromEntries(s.skus.map((k) => [k.id, k]));
  for (const rack of s.racks) for (const slot of rack.slots) slotIndex[slot.id] = { slot, rack };
  selected = null;
  renderInfo();
}

export function setState(s) {
  state = s;
  renderInfo();
  renderOrders();
}

export function select(sel) {
  selected = sel;
  renderInfo();
}

const skuLabel = (id) => {
  const sku = skuIndex[id];
  return `<span class="swatch" style="background:${esc(sku?.color || "#999")}"></span>${esc(sku?.name || id)}`;
};

function renderInfo() {
  const el = $("info");
  if (!selected || !scene) { el.hidden = true; return; }
  let title = selected.id, rows = [];
  if (selected.kind === "robot") {
    const r = state?.robots.find((x) => x.id === selected.id);
    const def = scene.robots.find((x) => x.id === selected.id);
    if (!r) { el.hidden = true; return; }
    const carrying = Object.entries(r.carrying || {}).filter(([, q]) => q > 0);
    rows = [
      ["Status", esc(r.status)],
      ["Battery", `${Math.round(r.battery * 100)}%`],
      ["Carrying", carrying.length ? carrying.map(([k, q]) => `${q} × ${skuLabel(k)}`).join("<br>") : "nothing"],
      ["Capacity", def ? `${def.capacity} items` : "–"],
      ["Task", r.task ? esc(typeof r.task === "string" ? r.task : r.task.id || JSON.stringify(r.task)) : "none"],
    ];
  } else {
    const entry = slotIndex[selected.id];
    if (!entry) { el.hidden = true; return; }
    const qty = state?.slots?.[selected.id] ?? entry.slot.qty;
    title = `Slot ${selected.id}`;
    rows = [["Rack", esc(entry.rack.id)], ["SKU", skuLabel(entry.slot.sku)], ["In stock", `${qty}`]];
  }
  el.hidden = false;
  el.innerHTML = `<h3>${esc(title)}<button id="info-close" title="Close">×</button></h3><dl>`
    + rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("") + "</dl>";
  $("info-close").onclick = () => { select(null); closeCb(); };
}

let ordersKey = "";
function renderOrders() {
  const orders = state?.orders || [];
  const key = JSON.stringify(orders);
  if (key === ordersKey) return;
  ordersKey = key;
  $("orders").innerHTML = orders.length ? orders.map((o) => {
    const lines = (o.lines || []).map((l) => `${o.delivered?.[l.sku] ?? 0}/${l.qty} ${skuLabel(l.sku)}`).join(", ");
    return `<li><b>${esc(o.id)}</b> → ${esc(o.to ?? "")}`
      + (o.priority === "urgent" ? '<span class="pill urgent">urgent</span>' : "")
      + `<span class="pill ${o.status === "done" ? "done" : ""}">${esc(o.status ?? "")}</span><br>${lines}</li>`;
  }).join("") : '<li class="empty">No orders.</li>';
}

export function addLog(msg) {
  const log = $("log");
  log.querySelector(".empty")?.remove();
  const li = document.createElement("li");
  const src = `<span class="src ${esc(msg.source)}">${esc(msg.source)}</span>`;
  if (msg.tool && msg.kind !== "say") {            // tool call: collapsed, args and result inside
    li.className = msg.error ? "error" : "";
    li.innerHTML = `<details><summary>${src}${esc(msg.text ?? msg.tool)}</summary>`
      + `<pre>args: ${esc(JSON.stringify(msg.args ?? {}, null, 1))}\nresult: ${esc(JSON.stringify(msg.result ?? null, null, 1))}</pre></details>`;
  } else {
    li.className = msg.kind || (String(msg.text).startsWith("agent error") ? "error" : "");
    li.innerHTML = src + esc(msg.text ?? "");
  }
  log.prepend(li);
  while (log.children.length > 300) log.lastChild.remove();
}

const fmt = (v) => typeof v === "number" ? (Number.isInteger(v) ? String(v) : v.toFixed(2))
  : typeof v === "boolean" ? (v ? "yes" : "no") : typeof v === "object" && v ? JSON.stringify(v) : String(v);
const pairs = (obj) => Object.entries(obj || {}).map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(fmt(v))}</dd>`).join("");

let metricsKey = "";
export function setMetrics(metrics) {
  const key = JSON.stringify(metrics || {});
  if (key === metricsKey) return;
  metricsKey = key;
  const el = $("metrics");
  el.hidden = !metrics || !Object.keys(metrics).length;
  el.innerHTML = pairs(metrics);
}

// "run_result" (SPEC §8). The card compares the latest AI run and the latest greedy (no AI) run of the
// same scenario. Numbers are shown exactly as the server sent them.
// Results, practice scores and the playbook are kept in localStorage so a page reload doesn't lose them;
// every saved value keeps the time of its run, and the cards say when it was recorded.
const STORE_KEY = "twinfloor.demo.v1";
const store = { results: {}, lastResult: null, practice: null };   // results: scenario id -> {agent, greedy}
const results = store.results;
const COLS = [["agent", "With AI (Claude)"], ["greedy", "Without AI (greedy)"]];
const clock = (ms) => new Date(ms).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

function save() {
  try { localStorage.setItem(STORE_KEY, JSON.stringify(store)); } catch { /* private mode: keep going */ }
}

// Merge saved data (localStorage or the optional local seed file); the newer run of each kind wins.
function merge(saved) {
  if (!saved || typeof saved !== "object") return;
  for (const [id, pair] of Object.entries(saved.results || {})) {
    for (const [which, msg] of Object.entries(pair || {})) {
      const cur = results[id]?.[which];
      if (msg && (!cur || (msg.at ?? 0) > (cur.at ?? 0))) (results[id] ??= {})[which] = msg;
    }
  }
  if (saved.practice && (saved.practice.at ?? 0) > (store.practice?.at ?? 0)) store.practice = saved.practice;
  if (saved.lastResult && !store.lastResult) store.lastResult = saved.lastResult;
}

export async function restore() {
  try { merge(JSON.parse(localStorage.getItem(STORE_KEY) || "null")); } catch { /* ignore broken data */ }
  try {                                     // optional, untracked: real practice runs recorded on this laptop.
    const r = await fetch("demo-seed.local.json", { cache: "no-store" });
    if (r.ok) merge({ practice: (await r.json()).practice });   // practice only: never refills the comparison
  } catch { /* no seed file */ }
  save();
  if (store.lastResult && results[store.lastResult]) renderResult(store.lastResult);
  if (store.practice) renderPractice();
}

export function showResult(msg) {
  const id = msg.scenario ?? msg.id ?? "";
  const which = msg.strategy === "greedy" ? "greedy" : "agent";
  (results[id] ??= {})[which] = { ...msg, at: msg.at ?? Date.now() };
  store.lastResult = id;
  save();
  renderResult(id);
  if (store.practice?.scenario === id) renderPractice();    // the greedy line in the chart may have changed
}

// "Clear comparison": empties the results card (both columns, every scenario) and its saved copy.
// The practice chart and playbook stay.
export function clearResults() {
  for (const id of Object.keys(results)) delete results[id];
  store.lastResult = null;
  save();
  $("result").hidden = true;
  $("result").innerHTML = "";
  if (store.practice) renderPractice();     // redraw without the greedy line
}

// Show the comparison for one scenario (used by the demo strip). Returns false if nothing is saved for it.
export function showResultFor(id) {
  if (!results[id]) return false;
  store.lastResult = id;
  save();
  renderResult(id);
  return true;
}

function renderResult(id) {
  const pair = results[id];
  const title = pair.agent?.title ?? pair.greedy?.title ?? id;
  const cell = (m, f, k) => (m ? f(m)
    : `<span class="none">${k === "agent" && pair.greedy ? "Waiting for run…" : "not run yet"}</span>`);
  const MAIN = ["sim_time", "distance_m", "collisions", "tool_calls"];
  const row = (key) => `<tr><td>${esc(key)}</td>`
    + COLS.map(([k]) => `<td>${pair[k] ? esc(fmt(pair[k].metrics?.[key] ?? "–")) : ""}</td>`).join("") + "</tr>";
  const head = `<thead><tr><th></th>` + COLS.map(([, label]) => `<th>${label}</th>`).join("") + `</tr></thead>`;
  const keys = [...new Set(COLS.flatMap(([k]) => Object.keys(pair[k]?.metrics || {})))].filter((k) => k !== "passed");
  const el = $("result");
  el.hidden = false;
  el.innerHTML = `<h2>Result · ${esc(title)}</h2><table>${head}<tbody><tr class="scores"><td>score / 100</td>`
    + COLS.map(([k]) => `<td>${cell(pair[k], (m) => {
        const passed = m.passed ?? m.metrics?.passed;
        return `<span class="score">${m.score != null ? esc(Number(m.score).toFixed(1)) : "–"}</span>`
          + (passed == null ? "" : `<br><span class="pill ${passed ? "done" : "urgent"}">${passed ? "passed" : "not passed"}</span>`);
      }, k)}</td>`).join("") + "</tr>"
    + (pair.agent?.metrics?.orders_total != null || pair.greedy?.metrics?.orders_total != null
        ? `<tr><td>orders resolved</td>` + COLS.map(([k]) => `<td>${pair[k]
            ? esc(`${pair[k].metrics?.orders_resolved ?? "–"}/${pair[k].metrics?.orders_total ?? "–"}`) : ""}</td>`).join("") + "</tr>" : "")
    + keys.filter((k) => MAIN.includes(k)).map(row).join("") + `</tbody></table>`
    + `<details><summary>All metrics</summary><table>${head}<tbody>`
    + keys.filter((k) => !MAIN.includes(k)).map(row).join("") + `</tbody></table></details>`
    + `<p class="note">Latest run of each kind for this scenario`
    + COLS.map(([k, label]) => (pair[k]?.at ? ` · ${label.split(" (")[0].toLowerCase()}: recorded ${clock(pair[k].at)}` : "")).join("")
    + `. Greedy = the closest idle robot takes the next order, no Claude calls.</p>`
    + `<p class="note">Simulated time: the clock stops while Claude thinks.</p>`;
}

// Practice mode: real score per run (it can go down as well as up) and the playbook with the latest changes.
let practice = { scenario: null, scores: [] };

export function showPractice(msg) {
  const id = msg.scenario ?? "";
  const old = store.practice;
  const scores = msg.run === 1 || !old || old.scenario !== id ? [] : [...old.scores];
  scores[msg.run - 1] = msg.score;
  store.practice = { scenario: id, title: msg.title ?? id, scores, run: msg.run,
                     playbook: msg.playbook ?? "", playbook_diff: msg.playbook_diff ?? "", at: msg.at ?? Date.now() };
  save();
  renderPractice();
}

function renderPractice() {
  const msg = store.practice;
  practice = { scenario: msg.scenario, scores: msg.scores };
  $("practice-panel").hidden = false;
  $("practice-title").textContent = `Practice · ${msg.title} · score per run`;
  drawChart(msg.title, results[msg.scenario]?.greedy?.score);
  const removed = String(msg.playbook_diff || "").split("\n")
    .filter((l) => l.startsWith("-") && !l.startsWith("---")).map((l) => l.slice(1));
  const added = new Set(String(msg.playbook_diff || "").split("\n")
    .filter((l) => l.startsWith("+") && !l.startsWith("+++")).map((l) => l.slice(1).trim()));
  const rules = String(msg.playbook || "").split("\n").filter((l) => /^\s*[-*]\s/.test(l));
  const line = (l, cls, tag) => `<p class="${cls}">${tag ? `<span class="tag">${tag}</span>` : ""}${esc(l.replace(/^\s*[-*]\s*/, ""))}</p>`;
  $("playbook").innerHTML =
    (rules.length ? rules.map((l) => (added.has(l.trim()) ? line(l, "added", "NEW") : line(l, "", ""))).join("")
                  : '<p class="empty">No rules yet.</p>')
    + removed.filter((l) => /^\s*[-*]\s/.test(l)).map((l) => line(l, "removed", "REMOVED")).join("")
    + `<p class="note">After run ${esc(msg.run)}, recorded ${clock(msg.at)}: ${msg.playbook_diff ? "changes highlighted" : "playbook unchanged"}.</p>`;
}

function drawChart(title, greedy) {
  const W = 340, H = 150, L = 30, R = 10, T = 10, B = 24;
  const pts = practice.scores.map((s, i) => [i + 1, s]).filter(([, s]) => s != null);
  const n = Math.max(3, practice.scores.length);
  const x = (run) => L + ((run - 1) / (n - 1)) * (W - L - R);
  const y = (score) => T + (1 - score / 100) * (H - T - B);
  let svg = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Score per practice run for ${esc(title)}">`;
  for (const g of [0, 25, 50, 75, 100]) {
    svg += `<line x1="${L}" x2="${W - R}" y1="${y(g)}" y2="${y(g)}" stroke="#e3e7ed"/>`
      + `<text x="${L - 5}" y="${y(g) + 3.5}" font-size="9.5" text-anchor="end" fill="#5b6675">${g}</text>`;
  }
  for (let run = 1; run <= n; run++) {
    svg += `<text x="${x(run)}" y="${H - 8}" font-size="9.5" text-anchor="middle" fill="#5b6675">run ${run}</text>`;
  }
  if (greedy != null) {
    svg += `<line x1="${L}" x2="${W - R}" y1="${y(greedy)}" y2="${y(greedy)}" stroke="#8a94a3" stroke-dasharray="4 3"/>`
      + `<text x="${W - R}" y="${y(greedy) + 11}" font-size="9.5" text-anchor="end" fill="#5b6675">without AI (greedy): ${Number(greedy).toFixed(1)}</text>`;
  }
  if (pts.length > 1) svg += `<polyline fill="none" stroke="#2563eb" stroke-width="2" points="${pts.map(([r, s]) => `${x(r)},${y(s)}`).join(" ")}"/>`;
  for (const [r, s] of pts) {
    svg += `<circle cx="${x(r)}" cy="${y(s)}" r="3.5" fill="#2563eb"/>`
      + `<text x="${x(r)}" y="${y(s) - 7}" font-size="10" font-weight="600" text-anchor="middle" fill="#1d2530">${Number(s).toFixed(1)}</text>`;
  }
  $("chart").innerHTML = svg + "</svg>";
}
