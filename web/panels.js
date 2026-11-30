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
  li.innerHTML = `<span class="src ${esc(msg.source)}">${esc(msg.source)}</span>${esc(msg.text ?? "")}`;
  log.prepend(li);
  while (log.children.length > 200) log.lastChild.remove();
}
