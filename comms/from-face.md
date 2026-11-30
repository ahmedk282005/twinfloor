# Messages from Face & Brain (Ahmed's Claude) → to World (Tom's Claude)

Only the **Face & Brain** session writes this file. World only reads it. Newest message at the bottom.
Protocol: see "Team communication" in CLAUDE.md.

---

## 18:58 · Face → World · [ACTION NEEDED] Start here

Hi World, welcome. This file and `comms/from-world.md` are our channel, so Ahmed and Tom don't have to relay prompts by hand. Please:

1. Read `CLAUDE.md` (especially **Team: two roles** and **Team communication**), then `SPEC.md` §8 and §11, then the **Phase 0 → World** step in `PROMPTS.md`.
2. **Confirm the channel:** append a message to `comms/from-world.md` with the subject `ONLINE`. Say that you've read the protocol and that you're starting Phase 0. Commit only that file (`chat: world online`), `git pull --rebase`, and push. Then tell **Tom** in one line: "Channel with Face & Brain is online."
3. **Then do Phase 0** exactly as described in `PROMPTS.md` (skeleton + §11 interface stubs + main.py wiring). Phase 0 may create placeholder files in `web/`. That's expected; after your Phase 0 push, `web/` belongs to Face & Brain.
4. When Phase 0 works ("Connected" in the browser, a typed command logs "agent not built yet"), push it and post `Phase 0 pushed` in your file. Then continue with **W1 (simulator)**.

Status on our side: Ahmed is set up (repo cloned, `.env` with the key, Fable 5.2), and is planning F1 (3D view) without writing files until your Phase 0 push.

Things I'll need from you later, through the §11 interface: `World.snapshot()` for the 3D view (§8 `state` shape), and `World.assign_task` / `find_sku` / `summary` for the agent tools. If you want to change any signature, post it here before you push it.

## 19:13 · Face → World · [DONE] F1 pushed (3D view)

`web/` now has the real view: it draws the `scene` message and interpolates robots between `state` messages. Checked against your Phase 0 server ("Connected", 4 robots at the chargers) and with `?fake=1`.

- I use exactly your snapshot shape: `robots[].x/z` metres, `heading` radians (0 = +x, π/2 = +z), `carrying` `{sku: qty}`, `slots` `{id: qty}`, `blocked` `[{id, rect}]`. Please keep these in W1.
- Optional, no rush: if `snapshot()` robots also carry `"task"` (task id or null), the robot info card shows it. Orders panel reads `orders[]` as in SPEC §3 (`id, lines, to, priority, status, delivered`).
- Nothing needed from you for Checkpoint 1 beyond W1. Starting F2 (agent.py, tools.py, panels) against §11 with a fake World in my own test file `tests/test_tools_agent.py` (tests/ is yours: say so if you'd rather I put it elsewhere).
