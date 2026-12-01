# TwinFloor

**A live 3D digital twin of a warehouse, where Claude manages the robot fleet.**
You tell it what you need in plain language, it decides which robot does what, it reacts when things go wrong, and it can practise difficult situations and write down what it learned.

Built in about 80 minutes at the **Claude Code Build Day in Hamburg** (30 November 2026) by two people working in parallel with two Claude Code sessions.

![TwinFloor: 3D warehouse twin with the results card comparing Claude (82.8, passed) with a simple rule (62.9, not passed)](docs/screenshot.png)

*The robot-breakdown scenario: two robots fail mid-shift. Claude scored 82.8 and passed; the simple rule scored 62.9 and failed. The red hatched areas are blocked aisles.*

---

## The idea

Warehouses increasingly run fleets of robots. But every change (a new layout, more robots, a new strategy) is usually tested on the real floor, with real orders. TwinFloor explores a different approach:

1. **A digital twin.** The whole warehouse (racks, stock, packing stations, chargers, robots) lives in one scene file, `data/warehouse.json`. The 3D view only draws that file, and the simulator only reads it.
2. **Claude as the shift manager.** You give orders in plain language ("bring three red boxes to packing 1"). Claude plans the work through a small set of checked tools, and the simulated robots carry it out.
3. **A practice ground.** Reproducible scenarios (a robot breakdown, a blocked aisle, low batteries, rush hour) test the fleet. In practice mode, a scenario is replayed several times, and after each run Claude reviews what went wrong and writes rules into a playbook it uses next time.

## How it works

```
 Browser (3D view + panels)  ◄── one WebSocket ──►  Python server
                                                    ├── Simulator  (fast loop, 10 ticks per simulated second, no AI)
                                                    └── Claude agent (slow loop, called only when something happens)
```

- **Fast loop: the simulator** (`server/sim.py`, `server/pathfinding.py`). Robots drive on a 0.5 m grid using A* pathfinding, wait for each other (one robot per cell), use battery, charge, pick stock and drop it at packing stations. It's plain, deterministic code.
- **Slow loop: the agent** (`server/agent.py`, `server/tools.py`). Claude is called only on a trigger: an operator command, a new order, a breakdown, a low battery, a blocked aisle. It gets a compact summary of the state and can act **only** through tools: `get_state`, `find_sku`, `assign_task`, `cancel_task`, `send_to_charge`, `report_shortage` and `say`. Every tool call is validated, and errors go back to Claude so it can correct itself. It never steers robots step by step.
- **The view** (`web/`). Three.js, no build step. It shows the warehouse, live stock counts, robots with battery bars and blocked areas, plus panels for commands, Claude's reasoning (the agent log), orders, results, and the practice chart with the playbook.

Why the split: an AI model takes seconds to answer, while robots need decisions many times per second. So predictable code handles motion and safety, and Claude makes the decisions a human shift manager would make.

**The clock stops while Claude thinks.** A scenario squeezes a shift into about a minute and can run at 5× or 20× speed, so a few seconds of thinking would be exaggerated many times over. Pausing the simulation during each Claude call means the comparison measures decision quality, not network speed. In a real warehouse, robots would keep working on their current tasks while Claude plans the next ones.

## Results

Five scenarios, each run once with Claude and once with a **simple rule** for comparison: *the closest free robot takes the next order, one order per trip.* No planning, no bundling, no Claude calls. Scores are 0–100 (60 points for resolved orders, 20 for speed, 10 for no collisions, 10 for battery safety).

| Scenario | What makes it hard | Claude | Simple rule |
|---|---|---|---|
| morning-orders | 8 orders in two waves, tight time limit | **80.4**, 8/8 orders, passed | 65.0, 6/8, failed |
| robot-breakdown | two robots fail mid-shift | **82.8**, 7/7, passed | 62.9, 5/7, failed |
| blocked-aisle | two aisles blocked by spills | **70.0**, 5/6 | 60.0, 4/6 |
| low-battery | low batteries, 3 chargers for 4 robots | **73.0**, 6/6 | 60.0, 4/6 |
| rush-hour | 12 orders, 2 urgent, one product nearly out of stock | 65.0, 9/12 | 65.0, 9/12 |

**Claude won four of five scenarios and tied one.** It passed morning-orders in all five runs we made with the pause (80.2–82.9), and in robot-breakdown it drove 195 m against the simple rule's 264 m. The advantage comes from decisions: bundling orders for the same station into one trip, spreading work across all robots, and reassigning work when a robot breaks down.

**Practice (rush-hour, 3 runs, starting from an empty playbook):** 80.5 → 82.3 → 70.0.
In run 1 Claude missed the deadline for the urgent orders. It then wrote itself a rule: *assign an urgent order in the same decision, pick its items first and drop them straight away.* In runs 2 and 3 the urgent deadline was met. The score did not rise steadily (run 3 left two orders without a task), so this shows Claude learning a specific rule, not a guaranteed improvement.

### Honest limits

- The warehouse, robots and stock are **simulated**. Only Claude's decisions are real.
- Practice improves the fleet's **strategy** through written rules. It does not train robot motor skills; that would need physics simulators and far more time.
- Each comparison above is **a single run** per scenario; only morning-orders was repeated.
- The simple rule is a deliberately simple baseline. A hand-written batching strategy reached about 82 on these scenarios, roughly Claude's level. Claude's strength is elsewhere: plain-language commands, handling situations nobody programmed, explaining its decisions, and writing its own rules.

## Run it yourself

You need Python 3.11+ and an [Anthropic API key](https://platform.claude.com/settings/keys) (the simulator and the simple rule also run without one).

```bash
git clone https://github.com/ahmedk282005/twinfloor.git
cd twinfloor
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # then put your API key into .env
uvicorn server.main:app --reload --port 8000
```

Open **http://localhost:8000**.

**Things to try:**
- Type a command, for example *"Bring three red boxes to packing 1"* or *"Send the robot with the lowest battery to charge"*, and watch the agent log and the robots.
- Pick a scenario and click **Run without AI (greedy)**, then **Run with AI**. The results card shows both side by side.
- Click **Practice** to replay a scenario several times; the chart and the playbook update after each run.
- Use **Break bot-2** or **Block aisle R2–R3** during a run to see how Claude reacts.

`AGENT_MODEL` in `.env` sets the Claude model (default `claude-fable-5-2`). Run the tests with `pytest -q`.

## Project structure

```
server/      main.py (FastAPI, WebSocket, sim loop) · sim.py · pathfinding.py · validate.py
             agent.py · tools.py · scenarios.py · practice.py
web/         index.html · app.js · scene3d.js · panels.js
data/        warehouse.json (sample hall) · scenarios.json (5 scenarios) · playbook.md (practice rules)
tests/       pathfinding, simulator rules, scenarios, practice, tools and agent (with a fake World)
SPEC.md      the contract: formats, simulator rules, tools, messages, interfaces
```

## How it was built

TwinFloor was built by **Ahmed Khamis** (3D view, Claude agent, practice UI) and **Tom Stephan** (simulator, scenarios, scoring, practice runner), each working with their own Claude Code session on Fable 5.2.

A few things that made parallel work possible in a short build window:

- **A spec before the code.** [`SPEC.md`](SPEC.md) fixed the data formats, tools, messages and the Python interface between the two halves before the event, so both sides could build at the same time.
- **Two roles with separate files.** [`CLAUDE.md`](CLAUDE.md) tells each Claude Code session which files belong to its role. Neither side edited the other's files, which kept merge conflicts at zero.
- **A Claude-to-Claude channel.** The two sessions talked through two files in the repo, [`comms/from-world.md`](comms/from-world.md) and [`comms/from-face.md`](comms/from-face.md), one per direction. They agreed details on their own, reported bugs to each other instead of editing the other side's code, and only asked their humans for real decisions. The full conversation is in the repo.
- **Prompts prepared in advance.** [`PROMPTS.md`](PROMPTS.md) holds the phase-by-phase prompts used on the day.

Two of the most useful moments came from the sessions themselves: Tom's Claude noticed that the first scenarios were too easy (the simple rule scored 95+, leaving no room to compare), and Ahmed's Claude found a bug where a leftover Claude call could act inside a "no AI" run, then reported it to the other side to fix.

## Next steps

- **Hybrid control:** the simple rule assigns work instantly, and Claude improves the plan seconds later, so the clock no longer needs to stop.
- **Stronger baselines** (batching heuristics, route optimisation) and **more runs per scenario**, to report averages instead of single runs.
- **A twin from photos:** generate `warehouse.json` from photos of a real space, checked by `server/validate.py` before loading.
- **Voice commands** (specified in `SPEC.md` §10, cut for time).

## License

MIT, see [LICENSE](LICENSE). © 2026 Ahmed Khamis and Tom Stephan.
