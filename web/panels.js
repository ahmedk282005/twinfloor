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

// "run_result" (SPEC §8): scenario id, run number, metrics, score, playbook diff. Shown as the server sent it.
export function showResult(msg) {
  const el = $("result");
  const m = msg.metrics || {};
  const id = msg.scenario ?? msg.id ?? "";
  const passed = msg.passed ?? m.passed;
  el.hidden = false;
  el.innerHTML = `<h2>Result · ${esc(id)}${msg.run != null ? ` · run ${esc(msg.run)}` : ""}</h2>`
    + `<div><span class="score">${msg.score != null ? esc(fmt(Math.round(msg.score * 10) / 10)) : "–"}</span> / 100`
    + (passed == null ? "" : `<span class="pill ${passed ? "done" : "urgent"}">${passed ? "passed" : "not passed"}</span>`)
    + `</div><dl>${pairs(m)}</dl>`;
}
