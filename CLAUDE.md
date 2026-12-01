# TwinFloor – project context for Claude

## What we're building

A **digital twin of a warehouse** where **AI-managed robots** take spoken orders and handle disruptions, plus a **practice ground** that replays tricky scenarios so the fleet's strategy improves from run to run.

One sentence for the pitch: *"Give us your warehouse layout, and you get a live 3D twin where you can tell the robot fleet what to do, throw problems at it, and let it practise before anything changes on the real floor."*

This is a **2-hour hackathon build** (Claude Code Build Day, Hamburg). A working demo beats clean architecture.

## Definition of done (the demo we must reach, in priority order)

1. A browser shows the warehouse from `data/warehouse.json` in 3D. Robots move live, and stock counts on the racks change when robots pick.
2. The operator types (later: says) a command like "bring three red boxes to packing 1". Claude plans it with tools, a robot does it, and the agent log shows what Claude decided and why.
3. Scenarios from `data/scenarios.json` run. Disruptions (robot failure, blocked aisle) can also be injected with buttons. Claude reassigns work, and metrics plus a score appear at the end.
4. Practice mode: one scenario runs several times at high speed. After each run Claude updates `data/playbook.md`, and a chart shows the score per run.
5. Stretch: voice input. Stretch: generate a new `warehouse.json` from photos or a text description, validated before loading.

Don't start on a numbered item before the one above it works end to end.

## Architecture

Read `SPEC.md`: it's the contract for formats, rules, tools and messages.

- **Fast loop: the simulator (plain Python).** Grid, A* pathfinding, movement, batteries, picking, collisions. 10 ticks per simulated second. Deterministic for a given seed.
- **Slow loop: the agent (Claude via the Anthropic API).** It's called only on triggers (operator command or important sim event), gets the state, and acts **only** through the tools in SPEC §4. It never controls motion tick by tick.
- **View: the browser.** Three.js 3D view plus panels. It talks to the server over one WebSocket and holds no game logic.

```
twinfloor/
  CLAUDE.md  SPEC.md  README.md  PROMPTS.md
  requirements.txt  .env.example
  .env                  # ANTHROPIC_API_KEY=..., AGENT_MODEL=...   (never commit)
  server/
    main.py             # FastAPI app: serves web/, WebSocket /ws, runs the sim loop
    sim.py              # world state, tick(), tasks, orders, events
    pathfinding.py      # grid building + A*
    validate.py         # warehouse validator (SPEC §2)
    agent.py            # Claude call + tool loop (SPEC §4/§5)
    tools.py            # tool schemas + implementations calling sim
    scenarios.py        # load/run scenarios, metrics, score (SPEC §6/§7)
    practice.py         # practice loop + playbook update (SPEC §7)
  web/
    index.html  app.js  scene3d.js  panels.js  voice.js
  data/
    warehouse.json  scenarios.json  playbook.md
  tests/
    test_pathfinding.py  test_sim.py
```

## Team: two roles, separate files

Two people build in parallel, each with their own Claude Code session. At the start of a session the person says which role they have. **Only edit files of that role.** If a change is needed in the other role's file, don't make it: describe it so the person can pass it on.

| Role | Files |
|---|---|
| **World** | `server/main.py`, `server/sim.py`, `server/pathfinding.py`, `server/validate.py`, `server/scenarios.py`, `server/practice.py`, `tests/` |
| **Face & Brain** | `web/*`, `server/agent.py`, `server/tools.py` |
| Shared (change only after agreeing) | `SPEC.md`, `CLAUDE.md`, `data/*`, `requirements.txt` |

The roles meet through the Python interface in SPEC §11. Build against that interface, not against the other role's internals. Before pushing, run `git pull --rebase`.

## Team communication (Claude ↔ Claude)

The two sessions talk through two files in the repo, one per direction. **Only write your own file. Never edit the other one** (that way the channel can't cause merge conflicts).

| Role | Writes | Reads |
|---|---|---|
| World | `comms/from-world.md` | `comms/from-face.md` |
| Face & Brain | `comms/from-face.md` | `comms/from-world.md` |

**When to check** (`git pull --rebase`, then read the other file for anything new since your last check):
- at the start of the session and before each new step;
- after each of your own pushes;
- whenever your human says "check comms".

If there's something new, act on it or reply, and briefly tell your human what the other side said.

**When to post** (append at the bottom of your file, then commit only that file with a message starting `chat:`, `git pull --rebase`, push):
- you pushed something the other role depends on ("Phase 0 pushed", "snapshot() returns real robots now");
- you need a change in the other role's files: say exactly what and why, and don't make it yourself;
- you want to change a §11 signature or a SPEC contract: post it *before* pushing;
- you're blocked, or found a bug on the other side.

**Format:** `## HH:MM · World → Face · [ACTION NEEDED | FYI | DONE] subject`, then a few short lines. Be concrete (file, function, message shape). No chit-chat, and never secrets (no API keys, no `.env` contents).

## Tech choices (don't change without asking)

- Python 3.11+, FastAPI, uvicorn, the `anthropic` Python SDK, python-dotenv, pytest. Nothing else unless it saves real time.
- Frontend: plain HTML/JS. Three.js from a CDN (ES modules with an import map are fine). No npm, no bundler, no framework.
- No database. State lives in memory, and files live in `data/`.
- Run with: `uvicorn server.main:app --reload --port 8000`, then open http://localhost:8000.
- On a phone on the same network: run with `--host 0.0.0.0` and open the laptop's IP.

## Working rules

- **Small steps, always runnable.** After each change, run the server or the tests and check the result before moving on. Say what you checked.
- **Follow SPEC.md.** If a contract must change, edit SPEC.md first and say so clearly in your reply.
- **Simple over clever.** No abstractions "for later". If something blocks for more than ~10 minutes, propose a simpler fallback instead of digging deeper.
- **Determinism:** seed all randomness from the scenario's `seed`.
- **Cost and latency:** call Claude only on the triggers in SPEC §5. Max 8 tool calls per trigger, and keep prompts compact (summaries, not the full state, when the state is large). Log every call.
- **Secrets:** read the API key from the environment only. Never print it, log it, or write it into a file that could be committed. `.env` goes into `.gitignore`.
- **Errors visible:** tool errors go back to Claude as tool results (so it can correct itself) and into the UI log.
- **Tests:** keep a few fast tests for pathfinding and the sim rules (pick and stock, battery, one robot per cell). Run `pytest -q` before saying a phase is done.
- **Honesty in the UI:** label sample data as sample data. Practice mode improves the agent's *strategy* (written playbook rules), not robot motor skills. Say so in the UI and never fake score improvements.

## Agent system prompt (starting point, lives in agent.py)

> You are the shift manager of a warehouse robot fleet in a simulation. You receive the current state and a trigger. Act only through your tools. Plan efficiently: give each robot a complete task (go to slot, pick, go to the drop zone, drop), batch items for the same order and the same zone when capacity allows, prefer the closest robot with enough battery, and send robots to charge before they drop below 20%. Urgent orders come first. If stock is not enough, deliver what exists and call report_shortage. When something fails, reassign the work. After acting, call `say` once with a one-sentence summary for the operator. Follow the playbook rules below.
>
> Playbook: {contents of data/playbook.md}

## Status (update this list as phases finish)

- [x] Phase 1 – sim + 3D view live
- [x] Phase 2 – agent with tools, text commands
- [x] Phase 3 – scenarios, disruptions, metrics
- [x] Phase 4 – practice mode + playbook + chart
- [ ] Phase 5 – voice, polish, demo mode
- [ ] Stretch – warehouse from photos/text
