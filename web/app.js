// Phase 0 placeholder (created by World). From here on web/ belongs to Face & Brain.
// Connects to /ws, shows the connection status, sends commands, prints log messages.
const $ = (id) => document.getElementById(id);

function connect() {
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  ws.onopen = () => { $("status").textContent = "Connected"; $("status").className = "on"; };
  ws.onclose = () => {
    $("status").textContent = "Disconnected"; $("status").className = "off";
    setTimeout(connect, 1000);
  };
  ws.onmessage = (e) => {
    const msg = JSON.parse(e.data);
    if (msg.type === "scene") {
      $("scene").textContent = `${msg.scene.name}: ${msg.scene.racks.length} racks, ${msg.scene.robots.length} robots`;
    } else if (msg.type === "state") {
      $("state").textContent = `t = ${msg.t.toFixed(1)} s, ${msg.speed}×${msg.paused ? ", paused" : ""}`;
    } else if (msg.type === "log") {
      const li = document.createElement("li");
      li.textContent = `[${msg.source}] ${msg.text}`;
      $("log").prepend(li);
    }
  };
  window.ws = ws;
}

$("cmd").addEventListener("submit", (e) => {
  e.preventDefault();
  const text = $("text").value.trim();
  if (!text || window.ws?.readyState !== WebSocket.OPEN) return;
  window.ws.send(JSON.stringify({ type: "command", text }));
  $("text").value = "";
});

connect();
