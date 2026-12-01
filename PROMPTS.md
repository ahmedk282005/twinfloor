# Prompts for Claude Code (Fable 5.2)

> **Historical record:** these are the prompts prepared for and used on the build day (30 November 2026). Some steps describe features that were later removed again, such as the stage-demo buttons.

Two roles work in parallel, each in their own Claude Code session in the same repo (see CLAUDE.md → Team: two roles, separate files):

- **World** (partner): simulator, server loop, scenarios, practice runner
- **Face & Brain** (Ahmed): 3D view and panels, the Claude agent, the playbook update, the pitch

Claude reads `CLAUDE.md` automatically when it starts in the project folder. **Start every session by saying your role**, for example "I'm the Face & Brain role." Then paste the prompts for your role in order. Each step ends with a **check**: do it yourself before moving on.

**Tip:** for bigger steps, ask for a plan first ("Plan this first, don't write code yet"). Read it, correct it, then let it build.

**After every working step:** `git pull --rebase`, `git add -A`, `git commit -m "..."`, `git push`.

---

## Phase 0 – Setup (18:20–18:40, World runs it, Face & Brain prepares)

### World

```
I'm the World role. Read CLAUDE.md and SPEC.md. Set up the project skeleton exactly as in the
CLAUDE.md folder layout: requirements.txt, empty modules with docstrings, and a FastAPI app in
server/main.py that serves web/index.html and has a /ws WebSocket that sends the "scene" message
(shape as in SPEC §8) from data/warehouse.json on connect.
Create the Python interfaces from SPEC §11 as stubs with the exact signatures: World in
server/sim.py (snapshot() returns the robots from warehouse.json standing still), TOOL_SCHEMAS and
run_tool in server/tools.py, handle_trigger and review_run in server/agent.py (they only emit a
log message "agent not built yet"). Wire main.py to call them as described in SPEC §11.
Don't build the simulator yet. Tell me the commands to create a virtual environment, install,
and start the server. Then I'll commit and push.
```

**Check:** the server starts, http://localhost:8000 shows "Connected", and typing a command logs "agent not built yet". Push it.

### Face & Brain (while World runs Phase 0)

1. Clone the repo, and create `.env` with your key: `nano .env`, then write `ANTHROPIC_API_KEY=sk-ant-...` and `AGENT_MODEL=claude-haiku-5-5` (a cheap model while building; switch to `claude-fable-5-2` for the demo). Save with `Ctrl + O`, Enter, then `Ctrl + X`.
2. When World has pushed: `git pull`, create the venv, install, start the server, and check that "Connected" appears.

---

## Step 1 (18:40–19:15)

### W1 – Simulator (World)

```
Implement the fast loop from SPEC.md §3 behind the World interface from §11: server/pathfinding.py
(grid from warehouse.json, A*, 4-neighbour), server/sim.py (robots, tasks with steps
move_to/pick/drop, batteries, charging, one robot per cell with reservation and wait/replan, orders
and inventory, events) and server/validate.py (§2). Run the sim loop in main.py at 10 ticks per
simulated second with the speed factor, and broadcast "state" 10× per real second (§8).
Add a temporary debug endpoint POST /debug/task that calls world.assign_task, so I can test
without the agent. Write tests/test_pathfinding.py and tests/test_sim.py (path around a rack; pick
lowers stock; capacity limit; battery drain; two robots never share a cell). Run pytest and show me.
```

**Check:** `pytest -q` passes. A task sent through http://localhost:8000/docs → `/debug/task` makes a robot drive to a slot, pick, and drop at a packing zone. Push.

### F1 – 3D view (Face & Brain)

```
I'm the Face & Brain role. Build the 3D view in web/ as in SPEC.md §9, using Three.js from a CDN
and no build step. Draw everything from the "scene" message: floor with a subtle grid, racks with
coloured boxes per slot (box count follows qty, max 12 per slot), zones as coloured floor patches
with labels, pillars, robots as rounded boxes with a heading arrow and a battery bar. Interpolate
robot positions between "state" messages so motion is smooth. Orbit camera, a clean light look,
shadows on. Clicking a robot or a slot shows a small info card. Add a ?fake=1 mode that moves the
robots in circles, so I can work without the simulator. Leave room on the right for panels
(command bar, agent log, orders) that come next.
```

**Check:** with `?fake=1`, robots move smoothly, and the layout matches `warehouse.json` (4 racks, 2 packing zones, 3 chargers in one corner, 4 robots). Push.

### ✅ Checkpoint 1 (19:15, together)

Both pull and run the real server. **Done when:** a task sent through `/debug/task` makes a robot drive in the 3D view, and the stock on its rack shrinks. If the 3D view isn't working by now, switch to a 2D top view (canvas) and move on.

---

## Step 2 (19:15–19:50)

### W2 – Scenarios, metrics, disruptions (World)

```
Implement SPEC.md §6 and the metrics and score from §7 in server/scenarios.py: load
data/scenarios.json, reset the World from warehouse.json plus the scenario's "start" overrides,
release orders and events at their "at" time, track all metrics, check the success conditions,
and send "run_result". Handle the browser messages "run_scenario" (live mode), "control"
(pause/resume/speed/reset) and "inject" (§8) in main.py. Remove /debug/task once the agent works.
Test morning-orders and robot-breakdown with a simple built-in fallback strategy (closest idle
robot takes the next order) so you don't depend on the agent, and show me the results.
```

**Check:** both scenarios finish with a score. In `robot-breakdown`, bot-2 stops and its order gets reassigned. Collisions stay at 0. Push.

### F2 – Agent and tools (Face & Brain)

```
Implement the slow loop from SPEC.md §4 and §5 in server/tools.py (TOOL_SCHEMAS and run_tool for
get_state, find_sku, assign_task, cancel_task, send_to_charge, report_shortage, say; errors come
back as {"error": ...}) and server/agent.py (handle_trigger with the Anthropic SDK, model from
AGENT_MODEL, the system prompt from CLAUDE.md with data/playbook.md inserted, max 8 tool calls,
emit "log" and "agent_status" messages for every step). Only touch my own files and use the World
interface from SPEC §11.
In the web UI add: a command bar, an agent log panel (newest at the top, each tool call collapsible
with args and result), an orders panel, a scenario picker with a Run button, disruption buttons
(break bot-2, block the aisle between R2 and R3), a speed control, and a results card for
"run_result". Then test these commands and show me what happened:
1) "Bring three red boxes to packing 1"
2) "Send the robot with the lowest battery to charge"
3) "Which robot is closest to the blue crates?"
```

**Check:** all three commands work, a robot actually moves, red-box stock drops by 3, and the log shows Claude's reasoning and tool calls. Then check the **Usage** page in the Claude Console to see what the tests cost. Push.

### ✅ Checkpoint 2 (19:50, together)

**Done when:** a typed command moves a robot, **and** running `robot-breakdown` with the agent ends with a score, the agent having reassigned bot-2's work.

---

## Step 3 (19:50–20:15)

### W3 – Practice runner (World)

```
Implement the practice runner in server/practice.py (SPEC §7 and §11): run a scenario N times at
20×, pause the World while handle_trigger runs, collect metrics and a compact event log per run,
then call agent.review_run(...) and write the returned text to data/playbook.md. Send "run_result"
after each run, including the playbook diff. Handle "run_scenario" with mode "practice".
Run 3 practice runs of rush-hour and show me the scores.
```

### F3 – Playbook update and practice UI (Face & Brain)

```
Implement agent.review_run (SPEC §7): one Claude call that gets the run result, the event log and
the current playbook, and returns the new playbook text (at most 3 rule changes per run, max 12
rules, each tagged with the run number, rules that didn't help get removed).
In the UI add a Practice button (scenario plus number of runs, default 3), a score-per-run line
chart (plain SVG is fine), and a playbook panel that highlights the newest changes. Add this line
under the chart: "The robots' driving isn't learned here; the fleet manager's strategy is,
through written rules."
```

### ✅ Checkpoint 3 (20:15, together)

**Done when:** 3 practice runs finish, the chart shows 3 points, and the playbook contains sensible rules. If the score didn't go up, that's fine: show the real numbers.

---

## Step 4 (20:15–20:25): demo prep

**World:** start the practice runs for the pitch now (they take a few minutes), and fix anything flaky.

**Face & Brain:**

```
Polish for a 3-minute stage demo: a big readable title bar, an "agent is thinking…" indicator,
readable from 5 metres away, a "Demo reset" button (back to the start of morning-orders, keeping
the playbook) and a separate "Clear playbook" button. Switch AGENT_MODEL to claude-fable-5-2.
```

Only if everything works and there are at least 10 minutes left:

```
Add voice input as in SPEC.md §10 (web/voice.js): hold the mic button to talk, release to send;
show the live transcript; fall back to the text box if the API isn't available.
```

**20:25: feature freeze.** Rehearse the demo twice and record a backup video (`Cmd + Shift + 5` on a Mac).

---

## Emergency prompts (both roles)

**Something broke and you don't know why:**
```
The app is broken: <describe what you see, paste the error or the browser console>.
Find the cause before changing anything: tell me your top 2 hypotheses and how to check each one.
Then fix the most likely one with the smallest possible change, and verify.
```

**The bug is in my partner's file:**
```
I think the problem is in <file>, which belongs to the other role. Don't edit it. Explain exactly
what's wrong and what change is needed, in 3–5 lines I can send to my partner.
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
Make a scripted demo path: Demo reset → morning-orders live → I type one command → I press
"break bot-2" → results card → practice chart and playbook. Run it twice end to end and fix
anything flaky.
```
