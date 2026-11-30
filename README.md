# TwinFloor – build day playbook

*Working name, rename it if you like.* This is the plan for the team. `CLAUDE.md`, `SPEC.md` and `PROMPTS.md` are what you feed to Claude Code.

## The idea in one breath

You get a **3D digital twin of a warehouse**. A fleet of **robots in the twin takes orders in plain language** ("bring three red boxes to packing 1"), and **Claude acts as the shift manager**: it decides which robot does what and reacts when things go wrong. On top of that sits a **practice ground**: tricky scenarios (robot breaks down, aisle blocked, rush hour) are replayed at high speed, and after each run the fleet manager writes down what it learned. Logistics companies could test robot strategies and layout changes in the twin before touching the real floor.

## Be precise about "training" (judges will ask)

In robotics, "training robots" usually means **reinforcement learning**: a robot learns motor skills (gripping, walking) through millions of attempts in a physics simulator such as NVIDIA Isaac Sim or MuJoCo. That takes hours to days and lots of GPU power, so it's not a 2-hour project.

What we build trains the **brain of the fleet**, not the muscles of one robot:

| | Our project | Classic robot RL |
|---|---|---|
| What improves | Decisions: who takes which order, when to charge, how to react to failures | Motor control: how to move joints |
| How | Scenarios are replayed; Claude reviews each run and writes rules into a playbook | Millions of trial-and-error attempts change a neural network's weights |
| Time to see a result | Minutes | Hours to days |

Saying this openly makes the pitch stronger. It shows you understand the field, and the "fleet brain" is a real problem for logistics companies.

## Architecture in 30 seconds

- **Fast loop (Python simulator):** moves robots on a grid, finds paths (A*), drains batteries, changes stock. 10 times per simulated second. No AI here; it's deterministic code.
- **Slow loop (Claude):** called only when something happens (a command, a new order, a failure). It looks at the state and acts through a few fixed **tools** (`assign_task`, `send_to_charge`, …).
- **Browser:** 3D view (Three.js) and panels, connected to the server through one WebSocket (a connection that stays open so the server can push updates instantly).

Why the split: Claude takes seconds to answer, while robots need decisions many times per second. Real systems split it the same way, and it answers the safety question too: AI decides *what* to do, while predictable code decides *how* to move.

## Before the event (do this at home)

1. **Ask the organisers** whether you may bring prepared specs and prompts. Usually that's fine, but don't bring pre-written code; the build happens on site.
2. **Install:** Python 3.11+, Git, Chrome, and Claude Code. Make sure you can select Fable 5.2 in Claude Code (`/model`).
3. **API key:** the app itself calls Claude (the agent), and that's separate from Claude Code writing the code. Get an Anthropic API key with some credit, and put it in `.env` on the day. Never commit it.
4. **Rehearse Phase 0** from `PROMPTS.md` once at home in a throwaway folder: set up the skeleton, start the server, see the scene arrive. Then delete it. You'll know the setup steps work on your laptop.
5. **GitHub repo:** create an empty private repo, add your teammates, and put these 7 files in it (`README.md`, `CLAUDE.md`, `SPEC.md`, `PROMPTS.md`, `data/warehouse.json`, `data/scenarios.json`, `data/playbook.md`).
6. **Mic test:** open any site that uses the Web Speech API in Chrome and check that speech recognition works on your laptop.
7. **Phone hotspot** as a backup in case the venue Wi-Fi is slow (API calls and the voice input need internet).

## Team split (3 people)

| Person | Owns | Phases |
|---|---|---|
| A | Simulator, scenarios, metrics (Python) | 1A, 3 |
| B | 3D view and UI panels, voice | 1B, 5 |
| C (you?) | Agent, tools, practice loop, **pitch** | 2, 4, pitch |

Everyone uses their own Claude Code session in the same repo. `SPEC.md` is what keeps the parts compatible. Commit small and often; if two people edit the same file, talk first.

With 2 people: A does the simulator and the 3D view, C does the agent, practice loop and pitch.

## Timeline (build time 18:40–20:40)

| Time | Goal | Done when |
|---|---|---|
| 18:20–18:40 | Kickoff, team, Phase 0 | Server runs, scene arrives in the browser |
| 18:40–19:15 | Phase 1: sim + 3D view | Robots drive in 3D, stock changes |
| 19:15–19:45 | Phase 2: agent | A typed command makes a robot do the job |
| 19:45–20:10 | Phase 3: scenarios | Breakdown scenario: work gets reassigned, score shown |
| 20:10–20:30 | Phase 4: practice mode | 3 runs, chart, playbook |
| 20:30–20:40 | Phase 5 + **feature freeze** | Voice works, demo rehearsed twice |

**Hard rule:** at 20:30 nothing new gets built. Rehearse, and record a backup screen video of the full demo, in case something fails on stage.

## 3-minute pitch

1. **Problem (20 s):** Logistics hubs are adding robot fleets, but every change (a new layout, more robots, a new strategy) is tested on the real floor. Building simulations for this today is slow, specialist work.
2. **Live demo (2 min):**
   - The 3D twin with robots and live stock. "This is a warehouse as a scene file; the same pipeline works from photos." (Show the room twin or the photo stretch if it's done.)
   - Say one command into the mic, and a robot does it while the agent log explains the decision.
   - Press "break bot-2": Claude reassigns the work, and the order still arrives.
   - Show the practice chart and playbook. **Run the practice runs before the pitch**, since 3 runs take a few minutes, and show the result: "It practised rush hour three times; here's what it learned."
3. **Vision (30 s):** A twin of every hub. Logistics teams test strategies overnight in simulation before changing anything real. Honest limits: today it's the fleet's decisions that improve, not robot motion; physics-level training would plug in later through simulators like Isaac Sim.
4. **Close (10 s):** what you built in 2 hours with Claude Code and Fable 5.2.

## Likely questions, with honest answers

- **"Is this real robot training?"** It trains the fleet's decision-making, not motor skills. See the table above.
- **"Would you let an LLM control real robots?"** Only for high-level decisions. Motion, collision avoidance and safety stay in deterministic code, and every AI action goes through validated tools.
- **"What about latency?"** Claude is only called on events, never per tick. In practice mode the sim pauses while it thinks, so scores are fair.
- **"Where does the warehouse model come from?"** A scene file. It can come from a layout drawing, from photos (our earlier prototype rebuilt a room from 9 photos), or later from warehouse management system data.

## If things go wrong

| Problem | Fallback |
|---|---|
| 3D view isn't ready | Draw a 2D top view (canvas). It demos just as well. |
| Agent is slow or the network is bad | Switch to the phone hotspot; use a smaller prompt (see emergency prompts). |
| Voice doesn't work | Type. Mention voice as a one-line feature. |
| Practice scores go down | Show it honestly and explain why. It proves the numbers are real. |
| Nothing works at 20:30 | Use the "running out of time" emergency prompt, and demo the parts that run. |

## Sample data

`data/warehouse.json` is a 20 × 12 m demo hub: 4 racks with 16 slots, 8 SKUs, 3 chargers for 4 robots, an inbound dock, 2 packing stations and 2 pillars. `data/scenarios.json` has 5 scenarios. Both were checked by a script: every point lies inside the floor and in a free cell, every access point is next to its rack, and every point is reachable even while the aisle is blocked. Purple totes are deliberately almost out of stock (4 units) so `rush-hour` tests the shortage handling.
