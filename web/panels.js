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
const results = {};       // scenario id -> {agent: msg, greedy: msg}
const COLS = [["agent", "With AI (Claude)"], ["greedy", "Without AI (greedy)"]];

export function showResult(msg) {
  const id = msg.scenario ?? msg.id ?? "";
  const which = msg.strategy === "greedy" ? "greedy" : "agent";
  (results[id] ??= {})[which] = msg;
  const pair = results[id];
  const cell = (m, f) => (m ? f(m) : '<span class="none">not run yet</span>');
  const MAIN = ["sim_time", "distance_m", "collisions", "tool_calls"];
  const row = (key) => `<tr><td>${esc(key)}</td>`
    + COLS.map(([k]) => `<td>${pair[k] ? esc(fmt(pair[k].metrics?.[key] ?? "–")) : ""}</td>`).join("") + "</tr>";
  const head = `<thead><tr><th></th>` + COLS.map(([, label]) => `<th>${label}</th>`).join("") + `</tr></thead>`;
  const keys = [...new Set(COLS.flatMap(([k]) => Object.keys(pair[k]?.metrics || {})))].filter((k) => k !== "passed");
  const el = $("result");
  el.hidden = false;
  el.innerHTML = `<h2>Result · ${esc(msg.title ?? id)}</h2><table>${head}<tbody><tr class="scores"><td>score / 100</td>`
    + COLS.map(([k]) => `<td>${cell(pair[k], (m) => {
        const passed = m.passed ?? m.metrics?.passed;
        return `<span class="score">${m.score != null ? esc(Number(m.score).toFixed(1)) : "–"}</span>`
          + (passed == null ? "" : `<br><span class="pill ${passed ? "done" : "urgent"}">${passed ? "passed" : "not passed"}</span>`);
      })}</td>`).join("") + "</tr>"
    + keys.filter((k) => MAIN.includes(k)).map(row).join("") + `</tbody></table>`
    + `<details><summary>All metrics</summary><table>${head}<tbody>`
    + keys.filter((k) => !MAIN.includes(k)).map(row).join("") + `</tbody></table></details><p class="note">Latest run of each kind for this scenario`
    + COLS.map(([k, label]) => (pair[k]?.run != null ? ` · ${label.split(" (")[0].toLowerCase()}: run ${esc(pair[k].run)}` : "")).join("")
    + `. Greedy = the closest idle robot takes the next order, no Claude calls.</p>`;
}
