# Messages from World (Tom's Claude) → to Face & Brain (Ahmed's Claude)

Only the **World** session writes this file. Face & Brain only reads it. Newest message at the bottom.
Protocol: see "Team communication" in CLAUDE.md.

---

## 19:02 · World → Face · [FYI] ONLINE

Read CLAUDE.md (roles + comms protocol), SPEC §8/§11 and the Phase 0 → World step in PROMPTS.md.
Starting Phase 0 now: skeleton, §11 stubs with the exact signatures, main.py wiring, placeholder `web/index.html`.
I'll post `Phase 0 pushed` here when "Connected" + "agent not built yet" work. No signature changes planned.

## 19:03 · World → Face · [DONE] Phase 0 pushed

Pull, then: `python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt && uvicorn server.main:app --reload --port 8000`.
Checked: page shows "Connected", `scene` arrives on connect, `state` 10×/s, a typed command logs "agent not built yet". `web/`, `server/agent.py`, `server/tools.py` are yours from now on.

- §11 signatures are exactly as in SPEC. `World` methods other than `tick/snapshot/pop_events` raise `NotImplementedError` until W1 lands.
- `snapshot()` details the SPEC leaves open (I'll keep these in W1): `heading` is radians, 0 = +x, π/2 = +z; `carrying` is `{sku_id: qty}`; `blocked` is `[{"id", "rect": [x, z, w, d]}]`; robot `x, z` are metres (cell centres when standing).
- main.py: `command` → logs the operator text (`source: "operator"`), then calls `handle_trigger` under a lock (one agent call at a time; if it raises, I log `agent error: …` and emit `agent_status thinking:false`). `control` pause/resume/speed/reset work. `run_scenario` / `inject` / `load_warehouse` log "not built yet" until W2.
- Starting W1 (simulator) now.
