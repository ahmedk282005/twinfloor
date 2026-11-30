# Prompts for Claude Code (Fable 5.2)

Copy these into Claude Code in order. Each phase ends with a **check**: do it yourself before you start the next phase. Claude reads `CLAUDE.md` automatically when it starts in this folder, and the prompts point it to `SPEC.md`.

**Tip:** for each bigger phase, ask for a short plan first ("Plan this first, don't write code yet"). Read it, correct it, then let it build. Five minutes of planning saves twenty minutes of fixing.

The prompts are split for a **team of three** working in parallel (A = simulator, B = 3D view, C = agent and pitch). With two people, merge B into A. Everyone works in the same Git repo; pull often, and commit after every working step.

---

## Phase 0 – Setup (before 18:40, ~10 min, one person)

```
Read CLAUDE.md and SPEC.md. Set up the project skeleton exactly as in the CLAUDE.md folder layout:
requirements.txt, .gitignore (including .env), empty modules with docstrings, a FastAPI app in
server/main.py that serves web/index.html and has a /ws WebSocket that sends the "scene" message
from data/warehouse.json on connect. Don't build the simulator yet.
Then tell me the exact commands to create a virtual environment, install, and start the server.
```

**Check:** the server starts, http://localhost:8000 opens, and the browser console shows the `scene` message arriving.

---

## Phase 1 – Simulator and live 3D view (18:40–19:15)

### A – Simulator

```
Implement the fast loop from SPEC.md §3: server/pathfinding.py (grid from warehouse.json, A*, 4-neighbour)
and server/sim.py (robots, tasks with steps move_to/pick/drop, batteries, charging, one robot per cell
with reservation and wait/replan, orders and inventory, events list). Also server/validate.py (SPEC §2).
Run the sim loop in main.py at 10 ticks per simulated second with a speed factor, and broadcast "state"
messages 10× per real second as in SPEC §8.
Add a temporary debug endpoint POST /debug/task that queues a task, so we can test without the agent.
Write tests/test_pathfinding.py and tests/test_sim.py (path around a rack; pick lowers stock;
capacity limit; battery drain; two robots never share a cell). Run pytest and show me the result.
```

**Check:** `pytest -q` passes. Queuing a task through `/debug/task` (with curl or the auto-generated page at http://localhost:8000/docs) makes a robot drive to a slot, pick, and drop at a packing zone. You can see it in the `state` messages.

### B – 3D view

```
Build the 3D view in web/ as in SPEC.md §9, using Three.js from a CDN and no build step. Draw everything
from the "scene" message: floor with a subtle grid, racks with coloured boxes per slot (box count
follows qty, max 12 boxes drawn per slot), zones as coloured floor patches with labels, pillars,
robots as rounded boxes with a heading arrow and a battery bar. Interpolate robot positions between
"state" messages so motion is smooth. Orbit camera, a clean light look, shadows on.
Clicking a robot or a slot shows a small info card. Until the server sends real states, add a
?fake=1 mode that moves robots in circles, so I can work on the view without the simulator.
```

**Check:** with `?fake=1`, robots move smoothly. With the real server, the layout matches `warehouse.json` (4 racks, 2 packing zones, 3 chargers in one corner, 4 robots).

---

## Phase 2 – Agent with tools (19:15–19:45, person C; A helps)

```
Implement the slow loop from SPEC.md §4 and §5: server/tools.py (JSON schemas plus implementations
for get_state, find_sku, assign_task, cancel_task, send_to_charge, report_shortage, say, all validated)
and server/agent.py (Anthropic SDK, model from AGENT_MODEL, the system prompt from CLAUDE.md with the
playbook inserted, tool loop with max 8 tool calls, events batched while a call is running).
Wire "command" messages from the browser and the sim triggers from SPEC §5 to the agent.
Send "log" and "agent_status" messages for every step.
In the web UI add: a command bar, an agent log panel (newest at the top, each tool call collapsible
with args and result), and an orders panel. Remove the /debug/task endpoint when this works.
Test with these commands and show me what happened:
1) "Bring three red boxes to packing 1"
2) "Send the robot with the lowest battery to charge"
3) "Which robot is closest to the blue crates?"
```

**Check:** all three commands work, a robot actually moves, the red boxes stock drops by 3, and the log shows Claude's reasoning and tool calls.

---

## Phase 3 – Scenarios, disruptions, metrics (19:45–20:10)

```
Implement SPEC.md §6 and the metrics and score from §7 in server/scenarios.py: load data/scenarios.json,
reset the world from warehouse.json plus the scenario's "start" overrides, release orders and events at
their "at" time, track all metrics, check the success conditions, and send "run_result".
In the UI add: a scenario picker with a Run button (live mode), disruption buttons (break a robot,
block the aisle between R2 and R3, add an urgent order), a speed control (1×, 2×, 5×, 20×),
and a results card with metrics and score.
Run morning-orders and robot-breakdown in live mode and show me the results.
```

**Check:** both scenarios finish with a score. In `robot-breakdown`, bot-2 turns red and another robot finishes its order. Collisions stay at 0.

---

## Phase 4 – Practice mode (20:10–20:30)

```
Implement the practice loop from SPEC.md §7 in server/practice.py: practice mode pauses the sim while
Claude thinks; run a scenario N times at 20×; after each run, one Claude call reviews the metrics and a
compact event log and returns at most 3 rule changes; merge them into data/playbook.md (max 12 rules,
each tagged with the run number). Send run_result including the playbook diff.
In the UI add a Practice button (scenario plus number of runs, default 3), a small score-per-run line
chart (plain SVG is fine), and a panel that shows the current playbook with the newest changes highlighted.
Add one honest line under the chart: "The robots' driving isn't learned here; the fleet manager's
strategy is, through written rules."
Run 3 practice runs of rush-hour and show me the scores and the final playbook.
```

**Check:** 3 runs finish, the chart shows 3 points, and the playbook has rules that make sense. If the score didn't go up, that's fine: show the real numbers and say why in the pitch.

---

## Phase 5 – Voice, polish, demo mode (20:30–20:40)

```
Add voice input as in SPEC.md §10 (web/voice.js): hold the mic button to talk, release to send;
show the live transcript; fall back to the text box if the API isn't available.
Then polish for a 3-minute stage demo: a big readable title bar, an "agent is thinking…" indicator,
make sure everything is readable from 5 metres away, and add a "Demo reset" button that resets to
the start of morning-orders but keeps the playbook, plus a separate "Clear playbook" button.
```

**Check:** in Chrome, saying "bring two yellow parcels to packing 2" works.

---

## Stretch – Warehouse from photos or text

Only if everything above works.

```
Add a "New warehouse" dialog: upload 3–6 photos of a room OR describe a warehouse in text. Send them
to Claude with the warehouse.json schema from SPEC.md §2 and ask for a valid warehouse file (use our
cell size, put racks in rows with aisles at least 1.5 m wide, add chargers, a dock and two packing zones,
4 robots). Run server/validate.py on the result. If it fails, send the errors back to Claude once to fix.
Load it with "load_warehouse" and show it in 3D.
```

**Demo idea:** take photos of the event room, and 30 seconds later the robots drive through it.

---

## Emergency prompts

**Something broke and you don't know why:**
```
The app is broken: <describe what you see, paste the error or the browser console>.
Find the cause before changing anything: tell me your top 2 hypotheses and how to check each one.
Then fix the most likely one with the smallest possible change, and verify.
```

**Running out of time:**
```
We have <N> minutes left. Look at the CLAUDE.md status list and tell me the smallest set of changes
that gives a reliable demo of what already works. Cut or hide everything unfinished. No new features.
```

**The agent is too slow or too expensive:**
```
Agent calls take too long. Measure the prompt size and the number of calls per minute. Shrink get_state
to a compact summary, batch events more aggressively, and skip calls when no decision is needed.
Show me before/after numbers.
```

**The demo has to be reliable on stage:**
```
Make a scripted demo path: Demo reset → morning-orders live → I say one command → I press
"break bot-2" → results card → practice rush-hour 3 runs at 20×. Run it twice end to end and fix
anything flaky.
```
