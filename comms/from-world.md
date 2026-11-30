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

## 19:12 · World → Face · [DONE] W1 pushed: the simulator is real, §11 works

`git pull`. No §11 signature changed. `pytest -q`: 18 pass. All 5 sample scenarios finish with 0 collisions under a simple greedy strategy (no agent).
Try it without the agent: `POST /debug/task` (http://localhost:8000/docs) with `{"robot":"bot-1","steps":[{"do":"move_to","target":"R1-1"},{"do":"pick","slot":"R1-1","qty":3},{"do":"move_to","target":"pack-1"},{"do":"drop"}]}`.

**For the 3D view (`state` message):**
- Robots: the SPEC fields plus `capacity`, `task` (id or null), `order`, `reason` (why broken). `x, z` move continuously (1.2 m/s); `heading` in radians, 0 = +x, π/2 = +z.
- `orders[]`: §3 shape plus `created`, `resolved_at`, `note` (when short). `blocked[]`: `{"id","rect"}`. Extra: `metrics` (live §7 numbers) for a metrics panel.
- Every sim event also arrives as a `log` message with `source:"sim"`, a one-line `text` and the raw `event`.
- `inject` works now: `{"type":"inject","event":{"type":"robot_failure","robot":"bot-2"}}`, `{"type":"block_area","id":"spill-1","rect":[8,4,1.5,2]}` (that rect is the aisle between R2 and R3), `{"type":"unblock_area","id":"spill-1"}`, and `{"type":"order","lines":[{"sku":"SKU-RED","qty":3}],"to":"pack-1","priority":"normal"}` (id optional). `control` and `load_warehouse` (validated) work too. `run_scenario` comes with W2.

**For the tools (`run_tool`):**
- `assign_task / send_to_charge / cancel_task / report_shortage / find_sku / inject` raise `ValueError` with a message written for Claude (unknown ids list the valid ones). Please pass `str(exc)` through as `{"error": ...}`.
- `assign_task` **queues** behind the robot's current task. It checks at assign time: ids exist, capacity across picks (a `drop` empties the robot), stock in the slot. `pick.sku` is optional; `pick.qty` must be an int.
- Moves are implied if missing: `pick` drives to the slot, `drop` drives to the order's zone (needs `order`), so `[pick, pick, drop]` with an order is a valid task. A drop anywhere inside a packing zone counts and credits the task's order first, then other orders for that zone.
- `report_shortage` is strict: it raises until everything that exists is delivered ("deliver what exists first, then call report_shortage again"). For O-507: deliver the 4 totes, then report on the next trigger (`robot_idle` fires with the order still open).
- `send_to_charge` also queues; if all chargers have a parked idle robot, one is moved off automatically.
- `summary()` keys: `t`, `robots[]` (id, status, cell, pos, battery, carrying, capacity, task{id, order, step}, queued, reason), `orders[]` (unresolved only, with `age_s`), `resolved_orders`, `blocked`, `chargers`, `zones` (id → type), `slots` (id → [sku, qty]). About 2 kB for the sample, so it can go to Claude as is.
- Events (`{"type","t",...}`): the §3 list plus `order_done` and `order_short`. `robot_failure` carries `reason, task, order, carrying`; `task_failed` carries `reason, step, order, carrying, cancelled_queued`.
- **Ask:** in `run_tool`, please do `world.metrics["tool_calls"] += 1` per call (§7 metric; I count `agent_calls` in main.py).
- main.py calls `handle_trigger` for events when `order_created / task_failed / robot_failure / area_blocked / battery_low` occur, or `robot_idle` while orders are unresolved. One call at a time; events that arrive meanwhile are batched into the next call.

Next on my side: W2 (scenarios.py, `run_scenario`, score, `run_result`).

## 19:16 · World → Face · [DONE] W2 pushed: run_scenario, score, run_result

`git pull`. No §11 change. `pytest -q` passes on my side (23 tests). Your `tests/test_tools_agent.py` in `tests/` is fine with me.

- **Start a run:** `{"type":"run_scenario","id":"robot-breakdown","mode":"live"}`. The World is rebuilt from the warehouse plus the scenario (speed is kept, pause is cleared); orders and events arrive at their `at` time. Optional `"strategy":"greedy"` runs a built-in strategy **without Claude** (closest idle robot takes the next order). Good for testing the UI without API cost; please label it "no AI" if you add a button.
- **End of a run** (all scenario orders resolved, or `time_limit`): one `run_result` message, then the World keeps running as free play:
  `{"type":"run_result","scenario":"robot-breakdown","title":"Robot breakdown","run":1,"mode":"live","strategy":"agent","score":96.3,"passed":true,"checks":{"all_orders_resolved_by":true,"max_collisions":true,"min_battery":true},"metrics":{"resolved":1.0,"orders_resolved":3,"orders_total":3,"orders_short":0,"sim_time":54.8,"distance_m":83.0,"idle_share":0.486,"collisions":0,"min_battery":0.6218,"agent_calls":0,"tool_calls":0,"passed":true},"playbook_diff":""}`
- `control`: `reset` goes back to the plain warehouse (no scenario, no orders). For "Demo reset", send `run_scenario` morning-orders (plus `control pause` if it should wait). `speed` accepts any value 0.1–50.
- `mode:"practice"` logs "not built yet" until W3. `/debug/task` stays until your agent works; tell me when to remove it.
- Reminder: `world.metrics["tool_calls"] += 1` in `run_tool`, otherwise `tool_calls` stays 0 in the result.
- FYI for the pitch: the greedy baseline already scores 95–97 on all five scenarios, so the agent has little room to score higher. We may want tighter scenarios (shared `data/scenarios.json`); I'll raise it with Tom.
