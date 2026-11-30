// 3D view (SPEC §9). Draws the "scene" message and animates "state" messages. No game logic.
// Coordinates: warehouse x -> three x, warehouse z -> three z, y is up. Units are metres.
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";

const MAX_BOXES = 12;
const ZONE_COLORS = { charging: "#f2b632", dock: "#4a90d9", packing: "#35b46f" };
const STATUS_COLORS = { broken: "#d6453d", charging: "#d9a514", waiting: "#8a94a3" };
const BODY_COLOR = "#2f3947";

export function createView(container) {
  const renderer = new THREE.WebGLRenderer({ antialias: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  container.prepend(renderer.domElement);

  const scene = new THREE.Scene();
  scene.background = new THREE.Color("#eef1f5");
  const camera = new THREE.PerspectiveCamera(42, 1, 0.1, 300);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.maxPolarAngle = Math.PI / 2 - 0.05;

  scene.add(new THREE.HemisphereLight("#ffffff", "#c9d2de", 1.6));
  const sun = new THREE.DirectionalLight("#ffffff", 2.2);
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048);
  scene.add(sun, sun.target);

  let root = new THREE.Group();       // everything built from the warehouse file
  scene.add(root);
  let blockedGroup = new THREE.Group();
  let pickables = [];
  let slots = {};                     // id -> {boxes[], label, qty, color, hit}
  let robots = {};                    // id -> {group, body, label, cargo, from, to, ...}
  let skuColor = {};
  let blockedKey = "";
  let lastStateAt = 0, interval = 100;
  let selected = null, selectCb = () => {};
  const ring = new THREE.Mesh(new THREE.RingGeometry(0.36, 0.44, 40),
    new THREE.MeshBasicMaterial({ color: "#2563eb", side: THREE.DoubleSide }));
  ring.rotation.x = -Math.PI / 2;
  ring.visible = false;
  scene.add(ring);

  // ---------- helpers ----------
  function box(w, h, d, color, opts = {}) {
    const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d),
      new THREE.MeshStandardMaterial({ color, roughness: 0.8, ...opts }));
    m.castShadow = m.receiveShadow = true;
    return m;
  }

  function labelSprite(height) {
    const canvas = document.createElement("canvas");
    const tex = new THREE.CanvasTexture(canvas);
    tex.colorSpace = THREE.SRGBColorSpace;
    const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, transparent: true }));
    sprite.userData = { canvas, tex, height };
    return sprite;
  }

  // Draws a rounded pill with text (and an optional battery bar) onto a label sprite.
  function drawLabel(sprite, text, { bg = "rgba(255,255,255,.92)", fg = "#1d2530", dot = null, bar = null } = {}) {
    const { canvas, tex, height } = sprite.userData;
    const ctx = canvas.getContext("2d");
    const font = "600 44px system-ui, sans-serif";
    ctx.font = font;
    const pad = 22, dotW = dot ? 44 : 0;
    const w = Math.ceil(ctx.measureText(text).width) + pad * 2 + dotW, h = bar === null ? 72 : 100;
    canvas.width = w; canvas.height = h;
    ctx.font = font;
    ctx.fillStyle = bg;
    ctx.beginPath(); ctx.roundRect(0, 0, w, h, 20); ctx.fill();
    if (dot) { ctx.fillStyle = dot; ctx.beginPath(); ctx.roundRect(pad, 20, 32, 32, 6); ctx.fill(); }
    ctx.fillStyle = fg; ctx.textBaseline = "middle";
    ctx.fillText(text, pad + dotW, 38);
    if (bar !== null) {
      ctx.fillStyle = "#d5dae2"; ctx.beginPath(); ctx.roundRect(pad, 70, w - pad * 2, 14, 7); ctx.fill();
      ctx.fillStyle = bar < 0.2 ? "#d6453d" : bar < 0.4 ? "#e0a020" : "#2fa862";
      ctx.beginPath(); ctx.roundRect(pad, 70, Math.max(8, (w - pad * 2) * bar), 14, 7); ctx.fill();
    }
    tex.dispose();                    // canvas size changed: force a fresh upload
    tex.needsUpdate = true;
    sprite.scale.set((height * w) / h, height, 1);
  }

  function hatchTexture() {
    const c = document.createElement("canvas");
    c.width = c.height = 64;
    const ctx = c.getContext("2d");
    ctx.fillStyle = "rgba(214,69,61,.28)"; ctx.fillRect(0, 0, 64, 64);
    ctx.strokeStyle = "#d6453d"; ctx.lineWidth = 9;
    for (let i = -64; i <= 64; i += 32) { ctx.beginPath(); ctx.moveTo(i, 64); ctx.lineTo(i + 64, 0); ctx.stroke(); }
    const tex = new THREE.CanvasTexture(c);
    tex.wrapS = tex.wrapT = THREE.RepeatWrapping;
    tex.colorSpace = THREE.SRGBColorSpace;
    return tex;
  }
  const hatch = hatchTexture();

  function disposeTree(obj) {
    obj.traverse((o) => {
      o.geometry?.dispose();
      const mats = Array.isArray(o.material) ? o.material : o.material ? [o.material] : [];
      for (const m of mats) { if (m.map && m.map !== hatch) m.map.dispose(); m.dispose(); }
    });
  }

  // ---------- build from the warehouse file ----------
  function loadScene(wh) {
    scene.remove(root);
    disposeTree(root);
    root = new THREE.Group();
    scene.add(root);
    blockedGroup = new THREE.Group();
    root.add(blockedGroup);
    pickables = []; slots = {}; robots = {}; blockedKey = "";
    setSelected(null);
    skuColor = Object.fromEntries(wh.skus.map((s) => [s.id, s.color]));
    const { width: W, length: L } = wh.size;

    // Floor + grid (fine lines per cell, stronger lines per metre)
    const floor = new THREE.Mesh(new THREE.PlaneGeometry(W, L),
      new THREE.MeshStandardMaterial({ color: "#f7f8fa", roughness: 0.95 }));
    floor.rotation.x = -Math.PI / 2;
    floor.position.set(W / 2, 0, L / 2);
    floor.receiveShadow = true;
    root.add(floor);
    root.add(gridLines(W, L, wh.cell, "#e3e7ed", 0.004), gridLines(W, L, 1, "#cfd5de", 0.006));
    const edge = new THREE.LineSegments(
      new THREE.EdgesGeometry(new THREE.BoxGeometry(W, 0.02, L)),
      new THREE.LineBasicMaterial({ color: "#9aa4b2" }));
    edge.position.set(W / 2, 0.01, L / 2);
    root.add(edge);

    for (const z of wh.zones) buildZone(z);
    for (const o of wh.obstacles || []) {
      const [x, zz, w, d] = o.rect;
      const m = box(w, 2.6, d, "#9aa4b2");
      m.position.set(x + w / 2, 1.3, zz + d / 2);
      root.add(m);
    }
    for (const r of wh.racks) buildRack(r);
    for (const r of wh.robots) buildRobot(r);

    // Camera and light fitted to the floor
    const span = Math.max(W, L);
    controls.target.set(W / 2, 0, L / 2);
    camera.position.set(W / 2 - span * 0.5, span * 0.85, L / 2 + span * 0.95);
    controls.minDistance = 3; controls.maxDistance = span * 3;
    controls.update();
    sun.position.set(W * 0.25, span * 1.2, L * 0.1);
    sun.target.position.set(W / 2, 0, L / 2);
    const s = sun.shadow.camera;
    s.left = s.bottom = -span * 0.8; s.right = s.top = span * 0.8;
    s.near = 1; s.far = span * 4;
    s.updateProjectionMatrix();
  }

  function gridLines(W, L, step, color, y) {
    const pts = [];
    for (let x = 0; x <= W + 1e-6; x += step) pts.push(x, y, 0, x, y, L);
    for (let z = 0; z <= L + 1e-6; z += step) pts.push(0, y, z, W, y, z);
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(pts, 3));
    return new THREE.LineSegments(g, new THREE.LineBasicMaterial({ color }));
  }

  function floorPatch(rect, material, y) {
    const [x, z, w, d] = rect;
    const m = new THREE.Mesh(new THREE.PlaneGeometry(w, d), material);
    m.rotation.x = -Math.PI / 2;
    m.position.set(x + w / 2, y, z + d / 2);
    return m;
  }

  function buildZone(zone) {
    const color = ZONE_COLORS[zone.type] || "#999";
    const [x, z, w, d] = zone.rect;
    root.add(floorPatch(zone.rect, new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.3 }), 0.012));
    const outline = new THREE.LineSegments(
      new THREE.EdgesGeometry(new THREE.PlaneGeometry(w, d)), new THREE.LineBasicMaterial({ color }));
    outline.rotation.x = -Math.PI / 2;
    outline.position.set(x + w / 2, 0.02, z + d / 2);
    root.add(outline);
    for (const [px, pz] of zone.points || []) {
      const dot = new THREE.Mesh(new THREE.CircleGeometry(0.16, 24), new THREE.MeshBasicMaterial({ color }));
      dot.rotation.x = -Math.PI / 2;
      dot.position.set(px, 0.022, pz);
      root.add(dot);
    }
    const label = labelSprite(0.42);
    drawLabel(label, zone.id, { bg: color, fg: "#fff" });
    label.position.set(x + w / 2, 0.55, z + d + 0.25);
    root.add(label);
  }

  function buildRack(rack) {
    const [x, z, w, d] = rack.rect;
    const alongZ = d >= w;                       // slots are laid out along the longer side
    const len = alongZ ? d : w, depth = alongZ ? w : d;
    const levels = Math.max(1, rack.levels || 1), levelH = rack.height / levels;
    const frame = "#5d6878";
    for (const px of [x + 0.03, x + w - 0.03]) for (const pz of [z + 0.03, z + d - 0.03]) {
      const post = box(0.06, rack.height, 0.06, frame);
      post.position.set(px, rack.height / 2, pz);
      root.add(post);
    }
    for (let l = 0; l < levels; l++) {          // no top plate, so the top boxes stay visible
      const shelf = box(w, 0.04, d, "#c3cad4");
      shelf.position.set(x + w / 2, Math.max(0.03, l * levelH), z + d / 2);
      root.add(shelf);
    }
    const rackLabel = labelSprite(0.45);
    drawLabel(rackLabel, rack.id, { bg: "#2f3947", fg: "#fff" });
    rackLabel.position.set(alongZ ? x + w / 2 : x - 0.3, rack.height + 0.9, alongZ ? z + d + 0.3 : z + d / 2);
    root.add(rackLabel);

    const n = rack.slots.length, bay = len / n;
    const perLevel = Math.ceil(MAX_BOXES / levels);
    const bAlong = (bay / perLevel) * 0.76, bDepth = depth * 0.72, bH = levelH * 0.52;
    const geo = alongZ ? new THREE.BoxGeometry(bDepth, bH, bAlong) : new THREE.BoxGeometry(bAlong, bH, bDepth);
    rack.slots.forEach((slot, i) => {
      const color = skuColor[slot.sku] || "#999";
      const mat = new THREE.MeshStandardMaterial({ color, roughness: 0.7 });
      const start = (alongZ ? z : x) + i * bay;
      const boxes = [];
      for (let k = 0; k < MAX_BOXES; k++) {
        const level = Math.floor(k / perLevel), col = k % perLevel;
        const along = start + ((col + 0.5) * bay) / perLevel;
        const m = new THREE.Mesh(geo, mat);
        m.castShadow = m.receiveShadow = true;
        m.position.set(alongZ ? x + w / 2 : along, Math.max(0.05, level * levelH + 0.02) + bH / 2, alongZ ? along : z + d / 2);
        root.add(m);
        boxes.push(m);
      }
      // Invisible click target covering the whole bay; shown faintly when selected.
      const hit = new THREE.Mesh(
        alongZ ? new THREE.BoxGeometry(w + 0.06, rack.height, bay - 0.04) : new THREE.BoxGeometry(bay - 0.04, rack.height, d + 0.06),
        new THREE.MeshBasicMaterial({ color: "#2563eb", transparent: true, opacity: 0, depthWrite: false }));
      const mid = start + bay / 2;
      hit.position.set(alongZ ? x + w / 2 : mid, rack.height / 2, alongZ ? mid : z + d / 2);
      hit.userData = { kind: "slot", id: slot.id };
      root.add(hit);
      pickables.push(hit);
      const label = labelSprite(0.36);
      label.position.set(hit.position.x, rack.height + 0.3, hit.position.z);
      root.add(label);
      slots[slot.id] = { boxes, label, hit, color, qty: null };
      setSlotQty(slot.id, slot.qty);
    });
  }

  function setSlotQty(id, qty) {
    const s = slots[id];
    if (!s || s.qty === qty) return;
    s.qty = qty;
    const shown = Math.min(MAX_BOXES, Math.max(0, qty));
    s.boxes.forEach((b, k) => { b.visible = k < shown; });
    drawLabel(s.label, String(qty), { dot: s.color, fg: qty === 0 ? "#d6453d" : "#1d2530" });
  }

  function buildRobot(def) {
    const group = new THREE.Group();
    const body = new THREE.Mesh(new RoundedBoxGeometry(0.44, 0.2, 0.38, 3, 0.06),
      new THREE.MeshStandardMaterial({ color: BODY_COLOR, roughness: 0.5 }));
    body.position.y = 0.14;
    body.castShadow = true;
    body.userData = { kind: "robot", id: def.id };
    const arrow = new THREE.Mesh(new THREE.ConeGeometry(0.09, 0.2, 3),
      new THREE.MeshStandardMaterial({ color: "#ff8a1f", roughness: 0.5 }));
    arrow.rotation.z = -Math.PI / 2;            // tip points along +x = heading 0
    arrow.scale.x = 0.35;                       // flat triangle lying on the body
    arrow.position.set(0.12, 0.25, 0);
    const cargo = new THREE.Group();
    const rig = new THREE.Group();              // the part that turns with the heading
    rig.add(body, arrow, cargo);
    group.add(rig);
    const label = labelSprite(0.62);
    label.position.y = 1.05;
    group.add(label);
    group.position.set(def.at[0], 0, def.at[1]);
    root.add(group);
    pickables.push(body);
    const pose = { x: def.at[0], z: def.at[1], h: 0 };
    robots[def.id] = { group, rig, body, label, cargo, from: { ...pose }, to: { ...pose }, labelKey: "", cargoKey: "", status: "" };
    updateRobotLook(robots[def.id], { id: def.id, battery: def.battery, status: "idle", carrying: {} });
  }

  function updateRobotLook(r, s) {
    const labelKey = `${Math.round(s.battery * 100)}|${s.status}`;
    if (labelKey !== r.labelKey) {
      r.labelKey = labelKey;
      const broken = s.status === "broken";
      drawLabel(r.label, broken ? `${s.id} ✕` : s.id, { bar: s.battery, fg: broken ? "#d6453d" : "#1d2530" });
      r.body.material.color.set(STATUS_COLORS[s.status] || BODY_COLOR);
    }
    const cargoKey = JSON.stringify(s.carrying || {});
    if (cargoKey !== r.cargoKey) {
      r.cargoKey = cargoKey;
      disposeTree(r.cargo);
      r.cargo.clear();
      let k = 0;
      for (const [sku, qty] of Object.entries(s.carrying || {})) {
        for (let i = 0; i < qty && k < 8; i++, k++) {
          const m = box(0.15, 0.13, 0.15, skuColor[sku] || "#999");
          m.position.set(-0.13 + (Math.floor(k / 2) % 2) * 0.17, 0.31 + Math.floor(k / 4) * 0.14, k % 2 ? 0.09 : -0.09);
          r.cargo.add(m);
        }
      }
    }
  }

  // ---------- live state ----------
  function applyState(state) {
    const now = performance.now();
    if (lastStateAt) interval = Math.min(300, Math.max(50, now - lastStateAt));
    lastStateAt = now;
    for (const s of state.robots || []) {
      const r = robots[s.id];
      if (!r) continue;
      const cur = currentPose(r, now);
      const jump = Math.hypot(s.x - cur.x, s.z - cur.z) > 3;      // reset / teleport: don't glide
      r.to = { x: s.x, z: s.z, h: s.heading ?? 0 };
      r.from = jump ? { ...r.to } : cur;
      r.t0 = now;
      updateRobotLook(r, s);
    }
    for (const [id, qty] of Object.entries(state.slots || {})) setSlotQty(id, qty);
    const key = JSON.stringify(state.blocked || []);
    if (key !== blockedKey) {
      blockedKey = key;
      disposeTree(blockedGroup);
      blockedGroup.clear();
      for (const b of state.blocked || []) {
        const tex = hatch.clone();
        tex.repeat.set(b.rect[2], b.rect[3]);
        tex.needsUpdate = true;
        blockedGroup.add(floorPatch(b.rect, new THREE.MeshBasicMaterial({ map: tex, transparent: true }), 0.03));
      }
    }
  }

  function currentPose(r, now) {
    const a = r.t0 ? Math.min(1, (now - r.t0) / interval) : 1;
    let dh = (r.to.h - r.from.h) % (Math.PI * 2);
    if (dh > Math.PI) dh -= Math.PI * 2;
    if (dh < -Math.PI) dh += Math.PI * 2;
    return { x: r.from.x + (r.to.x - r.from.x) * a, z: r.from.z + (r.to.z - r.from.z) * a, h: r.from.h + dh * a };
  }

  // ---------- selection ----------
  function setSelected(sel) {
    if (selected?.kind === "slot" && slots[selected.id]) slots[selected.id].hit.material.opacity = 0;
    selected = sel;
    if (sel?.kind === "slot" && slots[sel.id]) slots[sel.id].hit.material.opacity = 0.18;
    ring.visible = sel?.kind === "robot";
  }

  const raycaster = new THREE.Raycaster();
  let downAt = null;
  renderer.domElement.addEventListener("pointerdown", (e) => { downAt = [e.clientX, e.clientY]; });
  renderer.domElement.addEventListener("pointerup", (e) => {
    if (!downAt || Math.hypot(e.clientX - downAt[0], e.clientY - downAt[1]) > 5) return;   // it was a drag
    const r = renderer.domElement.getBoundingClientRect();
    const p = new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
    raycaster.setFromCamera(p, camera);
    const hit = raycaster.intersectObjects(pickables, false)[0];
    const sel = hit ? { ...hit.object.userData } : null;
    setSelected(sel);
    selectCb(sel);
  });

  // ---------- render loop ----------
  function resize() {
    const w = container.clientWidth, h = container.clientHeight;
    if (!w || !h) return;
    renderer.setSize(w, h);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  }
  new ResizeObserver(resize).observe(container);
  resize();

  renderer.setAnimationLoop(() => {
    const now = performance.now();
    for (const r of Object.values(robots)) {
      const p = currentPose(r, now);
      r.group.position.set(p.x, 0, p.z);
      r.rig.rotation.y = -p.h;                  // heading 0 = +x, π/2 = +z
    }
    if (ring.visible && robots[selected?.id]) {
      const g = robots[selected.id].group.position;
      ring.position.set(g.x, 0.03, g.z);
    }
    controls.update();
    renderer.render(scene, camera);
  });

  return {
    loadScene,
    applyState,
    onSelect(cb) { selectCb = cb; },
    clearSelection() { setSelected(null); },
  };
}
