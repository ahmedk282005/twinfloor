# TwinFloor – Technical spec

This file is the contract between the parts of the system. If two people (or two Claude Code sessions) build different parts at the same time, they both follow this file, so the parts fit together at the end.

**Rule:** if a part needs a change to a contract here, change this file first, then the code, and tell the team.

---

## 1. Coordinate system and units

- Units are **metres** and **seconds**.
- The floor is the x–z plane. `x` runs across the warehouse (0 … width), `z` along it (0 … length), and `y` is up (only used for rendering).
- The navigation grid uses square cells of `cell` metres (0.5 m in the sample). Cell `(i, j)` covers `x ∈ [i·cell, (i+1)·cell)` and `z ∈ [j·cell, (j+1)·cell)`.
- A point `[x, z]` belongs to the cell `(floor(x/cell), floor(z/cell))`.
- A rectangle `rect` is always `[x, z, w, d]`: the corner with the smallest x and z, then the size along x and along z.

## 2. Warehouse file (`data/warehouse.json`)

This is the digital twin's "scene file". It's the same idea as the room demo: the 3D view only draws this file, and the simulator only reads this file.

```jsonc
{
  "name": "Demo hub (sample data)",
  "units": "m",
  "cell": 0.5,
  "size": { "width": 20, "length": 12, "height": 6 },
  "skus":   [ { "id": "SKU-RED", "name": "Red boxes", "color": "#e04848" } ],
  "racks":  [ { "id": "R1", "rect": [4, 2, 0.8, 8], "height": 3, "levels": 3,
                "slots": [ { "id": "R1-1", "sku": "SKU-RED", "qty": 40, "access": [3.75, 3.25] } ] } ],
  "zones":  [ { "id": "pack-1", "type": "packing", "rect": [16.5, 6, 3, 1.5], "points": [[17.75, 6.75]] } ],
  "obstacles": [ { "id": "pillar-1", "rect": [15, 5, 0.5, 0.5] } ],
  "robots": [ { "id": "bot-1", "type": "amr", "at": [0.75, 1.25], "battery": 0.9, "capacity": 5 } ]
}
```

- `racks[].slots[].access` is the floor point where a robot stands to pick from that slot. It's always in a free cell next to the rack.
- Zone `type` is one of `charging`, `dock`, `packing`. `points` are the exact spots robots drive to (chargers, drop points).
- Racks and obstacles block their cells. Zones don't block anything.
- Battery is `0.0 … 1.0`. Capacity is the number of items a robot can carry at once.

A **validator** (`server/validate.py`) must check any warehouse file before use: everything inside the floor, access points and zone points in free cells, every access point next to its rack, every SKU reference exists, and every access/zone point reachable from every robot. Generated warehouses (from photos or text) must pass it before they are loaded.

## 3. Simulator rules (the fast loop)

The simulator runs in Python on a fixed tick: **10 ticks per simulated second**. A `speed` factor (1×, 2×, 5×, 20×) controls how many ticks run per real second. Practice runs use high speed.

**Robot states:** `idle`, `moving`, `picking`, `dropping`, `charging`, `waiting`, `broken`.

| Rule | Value |
|---|---|
| Driving speed | 1.2 m/s along grid paths (4-neighbour moves) |
| Picking | 2 s + 1 s per item |
| Dropping | 2 s |
| Battery drain | 0.4% per second while moving or working, 0.05% per second while idle |
| Charging | +2% per second, only on a charger point; one robot per charger |
| Empty battery | At 0% the robot stops with status `broken` (reason `battery`) |
| Collisions | At most one robot per cell. A robot reserves its next cell before moving. If the cell is taken, it waits. If it has waited > 3 s, it plans a new path that treats other robots as obstacles. Two robots ending up in the same cell counts as a collision (should stay at 0). |
| Pathfinding | A* on the grid. Blocked cells: racks, obstacles, blocked areas from events. |

**Tasks.** A robot carries out a **task**: an ordered list of steps.

```jsonc
{ "id": "T-7", "robot": "bot-1", "order": "O-101",
  "steps": [ { "do": "move_to", "target": "R1-1" },
             { "do": "pick",    "slot": "R1-1", "sku": "SKU-RED", "qty": 3 },
             { "do": "move_to", "target": "pack-1" },
             { "do": "drop" } ] }
```

- `target` can be a slot id (drives to its access point), a zone id (drives to the first free point of that zone), or `[x, z]`.
- `pick` fails if the slot doesn't have enough stock or the robot's capacity would be exceeded. The task is then **stopped**, and an event is raised for the agent.
- Inventory changes happen in the simulator only: `pick` lowers the slot's `qty` and raises the robot's `carrying`; `drop` at a packing zone credits the order.

**Orders.**

```jsonc
{ "id": "O-101", "lines": [ { "sku": "SKU-RED", "qty": 3 } ], "to": "pack-1",
  "priority": "normal" | "urgent",
  "status": "open" | "in_progress" | "done" | "short",
  "delivered": { "SKU-RED": 0 } }
```

An order is `done` when every line has been delivered to its zone. It's `short` when the agent has called `report_shortage` because there isn't enough stock. Both `done` and `short` count as **resolved**.

**Events the simulator raises** (these trigger the agent, see §5):
`order_created`, `task_done`, `task_failed`, `robot_idle`, `robot_failure`, `battery_low` (below 20%), `area_blocked`, `area_unblocked`, `stock_low` (slot below 5).

## 4. Agent tools (what Claude may do)

Claude is the **slow loop**: a shift manager, not a joystick. It never moves robots step by step; it gives them tasks. These are the only tools. The JSON schemas go into the Anthropic API `tools` parameter.

| Tool | Input | What it does / returns |
|---|---|---|
| `get_state` | – | Compact snapshot: time, every robot (id, status, cell, battery, carrying, current task), open orders, blocked areas, chargers in use. |
| `find_sku` | `sku` | Slots that hold this SKU, with qty and the distance from each robot. |
| `assign_task` | `robot`, `order` (optional), `steps` (as in §3) | Validates (robot not broken, slot and zone ids exist, qty ≤ capacity) and queues the task. Returns `task_id` or a clear error message. |
| `cancel_task` | `robot` | Stops the robot's task. Anything carried stays on the robot. |
| `send_to_charge` | `robot` | Shortcut: a task that drives to a free charger point and charges up to 90%. |
| `report_shortage` | `order`, `note` | Marks the order `short` and tells the operator why. |
| `say` | `text` | Shows one short message to the operator in the UI log. |

**Agent loop.** Each trigger (a user command or a sim event) calls Claude once, with:

- the system prompt: role, rules, the tool list, and the current **playbook** (see §7);
- a fresh `get_state` result;
- the trigger itself.

Claude may call tools up to **8 times** per trigger. Then the loop stops. Several sim events that arrive while Claude is busy are batched into the next call. Every call is logged: trigger, Claude's text, the tool calls and their results.

**The simulation pauses while Claude thinks**, in live mode and in practice mode, so a run's score doesn't depend on network speed. The `state` message shows this as `paused_by: "agent"` (§8). A pause by the operator is separate and survives agent calls.

Model name comes from the environment: `AGENT_MODEL` (default `claude-fable-5-2`).

## 5. What triggers the agent

| Trigger | Example |
|---|---|
| Operator command (voice or text) | "Bring three red boxes to packing 1." "Send everyone with under 30% to charge." "Why is order 502 late?" |
| `order_created` | A new order arrives from a scenario. |
| `task_failed`, `robot_failure`, `area_blocked` | Something went wrong and work must be redistributed. |
| `robot_idle` with open orders | A robot is free and could take work. |
| `battery_low` | Plan charging before the robot runs flat. |

Events that need no decision (for example `task_done` with no open orders) don't call Claude. That keeps the cost and the latency down.

## 6. Scenarios (`data/scenarios.json`)

A scenario is a reproducible test: starting conditions, a stream of orders, disruptions, and what "passing" means.

```jsonc
{ "id": "robot-breakdown", "title": "Robot breakdown", "description": "...",
  "seed": 2, "time_limit": 300,
  "start":  { "robots": { "bot-1": { "battery": 0.18 } } },    // overrides warehouse.json
  "orders": [ { "id": "O-201", "at": 0, "lines": [...], "to": "pack-1", "priority": "normal" } ],
  "events": [ { "at": 25, "type": "robot_failure", "robot": "bot-2" },
              { "at": 15, "type": "block_area", "id": "spill-1", "rect": [8, 4, 1.5, 2] },
              { "at": 200, "type": "unblock_area", "id": "spill-1" } ],
  "success": { "all_orders_resolved_by": 270, "max_collisions": 0, "min_battery": 0.05,
               "urgent_done_by": 120 } }
```

`at` is in simulated seconds. The five sample scenarios: `morning-orders`, `robot-breakdown`, `blocked-aisle`, `low-battery`, `rush-hour`. In `rush-hour`, order O-507 asks for 6 purple totes but only 4 exist: the correct behaviour is to deliver what exists and call `report_shortage`.

## 7. Metrics, scoring and practice ("training")

**Metrics per run:** `resolved` (orders resolved / total), `sim_time` (until the last order resolved), `distance_m` (all robots), `idle_share`, `collisions`, `min_battery`, `agent_calls`, `tool_calls`, `passed` (all `success` conditions met).

**Score (0–100):** `60·resolved + 20·time_bonus + 10·(collisions == 0) + 10·(min_battery ≥ limit)`, where `time_bonus = max(0, 1 − sim_time / time_limit)`.

**Practice loop:**

1. Run scenario S in practice mode at 20× with the current `data/playbook.md`.
2. Afterwards, call Claude once with the metrics and a short event log, and ask: "What went wrong, and what rule would prevent it next time?" Claude returns at most 3 new or changed playbook rules.
3. Merge them into `data/playbook.md` (max 12 rules; Claude also removes rules that didn't help).
4. Repeat for N runs. Show the score per run as a chart, plus the playbook diff after each run.

Be honest about what this is: **the robots' driving is not learned.** What improves is the fleet manager's strategy, through written rules (sometimes called "reflection" or in-context learning). Scores can go down as well as up; show the real numbers.

## 8. WebSocket protocol (`ws://localhost:8000/ws`)

Every message is one flat JSON object: a `type` field plus the payload fields from the tables below at the top level. Example: `{"type": "log", "source": "agent", "text": "bot-1 is on its way"}`. The one exception is the warehouse file, which always travels under a `scene` key: `{"type": "scene", "scene": {…warehouse file…}}` from the server and `{"type": "load_warehouse", "scene": {…}}` from the browser.

**Server → browser**

| type | Payload | When |
|---|---|---|
| `scene` | the full warehouse file | on connect, and after loading a new warehouse |
| `state` | `t`, `speed`, `paused`, `paused_by` (`"operator"`, `"agent"` while Claude thinks, or `null`), `robots[]` (id, x, z, heading, status, battery, carrying), `slots{id: qty}`, `orders[]`, `blocked[]` | 10× per real second |
| `log` | `source` (`agent`, `sim`, `operator`), `text`, optional `tool`, `args`, `result` | whenever something happens |
| `agent_status` | `thinking: true/false` | around every Claude call |
| `run_result` | scenario id, run number, metrics, score, playbook diff | at the end of each run |

**Browser → server**

| type | Payload |
|---|---|
| `command` | `text`: what the operator said or typed |
| `run_scenario` | `id`, `mode` (`live` / `practice`), `runs` (practice only) |
| `control` | `action`: `pause`, `resume`, `speed` (with `value`), `reset` |
| `inject` | `event`: any scenario event, e.g. a robot failure from a button |
| `load_warehouse` | `scene`: a new warehouse file (validated on the server) |

## 9. 3D view

- Three.js from a CDN, one `index.html` plus a few `.js` files, **no build step**.
- Draws from the `scene` message: floor with grid lines, racks with coloured boxes per slot (the box count follows `qty`), zones as coloured floor patches with labels, obstacles, robots as small rounded boxes with a heading arrow and a battery bar.
- Robots move smoothly: interpolate between `state` messages.
- Click a robot: show its status, battery, carrying and task. Click a rack slot: show SKU and qty.
- Blocked areas show as red hatched floor patches.
- Side panels: command bar with a mic button, agent log (newest at the top, tool calls collapsed), orders list, metrics, scenario picker, practice chart.

## 10. Voice

The browser's Web Speech API (`SpeechRecognition` / `webkitSpeechRecognition`, works in Chrome). Press and hold the mic, release, and the transcript goes into the command bar and is sent. Chrome's speech recognition needs an internet connection. The text box always works as a fallback.

## 11. Python interfaces between the two roles

The team has two roles with separate files (see CLAUDE.md). These signatures are how their code meets. Phase 0 creates them as **stubs** (correct signatures, `raise NotImplementedError` or trivial bodies), so both roles can build against them from minute one.

**Owned by World** (`server/sim.py`):

```python
class World:
    t: float          # simulated seconds
    speed: float      # 1, 2, 5, 20
    paused: bool
    metrics: dict     # live metrics, keys as in §7

    def __init__(self, warehouse: dict, scenario: dict | None = None): ...
    def tick(self) -> None                       # advance 0.1 simulated seconds
    def snapshot(self) -> dict                   # payload of the "state" message (§8), without "type"
    def summary(self) -> dict                    # compact state for the agent's get_state tool
    def find_sku(self, sku: str) -> list[dict]   # [{"slot", "qty", "distances": {robot_id: metres}}]
    def assign_task(self, robot: str, steps: list[dict], order: str | None = None) -> str
                                                 # returns task id; raises ValueError("clear reason") if invalid
    def cancel_task(self, robot: str) -> None
    def send_to_charge(self, robot: str) -> str  # returns task id
    def report_shortage(self, order: str, note: str) -> None
    def inject(self, event: dict) -> None        # any scenario event (§6), e.g. from a UI button
    def pop_events(self) -> list[dict]           # sim events since the last call (§3 list), each {"type", "t", ...}
```

**Owned by Face & Brain** (`server/agent.py`, `server/tools.py`):

```python
# tools.py
TOOL_SCHEMAS: list[dict]                                 # Anthropic tool definitions for §4
def run_tool(world: World, name: str, args: dict) -> dict  # never raises: errors come back as {"error": "..."}

# agent.py
async def handle_trigger(world: World, trigger: dict, emit: Callable[[dict], Awaitable[None]]) -> None
    # trigger: {"kind": "command", "text": ...} or {"kind": "events", "events": [...]}
    # emit: sends a message to the browser, e.g. {"type": "log", ...} or {"type": "agent_status", ...}
async def review_run(result: dict, event_log: list[dict], playbook: str) -> str
    # practice mode: returns the new playbook text (§7)
```

**Who calls what** (`server/main.py`, owned by World):

- Every real tick slot: run `world.tick()` as often as `speed` requires (none while `paused`), then broadcast `world.snapshot()` as a `state` message 10× per real second.
- On a `command` message from the browser: `await agent.handle_trigger(world, {"kind": "command", "text": ...}, emit)`.
- After ticks: `world.pop_events()`. If any event needs a decision (§5) and the agent isn't busy, call `handle_trigger` with `{"kind": "events", ...}`; otherwise keep them for the next call.
- While `handle_trigger` runs, the sim does not tick (live and practice mode). Practice mode (`practice.py`): after each run call `agent.review_run(...)` and write the returned text to `data/playbook.md`.

**Rule:** if a role needs a different signature, change it here first, push, and tell the partner.
