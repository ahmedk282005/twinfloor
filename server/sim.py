"""World state, tick(), tasks, orders, events (SPEC §3, interface in §11).

The fast loop: plain Python, 10 ticks per simulated second, no randomness.
"""
from __future__ import annotations

import copy
import math
import random
from collections import deque

from server.pathfinding import NEIGHBOURS, Cell, Grid

TICK = 0.1                 # simulated seconds per tick
DRIVE_SPEED = 1.2          # m/s
PICK_BASE_S, PICK_PER_ITEM_S, DROP_S = 2.0, 1.0, 2.0
DRAIN_WORK = 0.004         # battery per second while moving or working
DRAIN_IDLE = 0.0005        # battery per second while idle or waiting
CHARGE_RATE = 0.02         # battery per second on a charger
CHARGE_TO = 0.9
BATTERY_LOW = 0.2
STOCK_LOW = 5
WAIT_REPLAN_S = 3.0        # waited longer than this: plan around the other robots
WAIT_GIVE_UP_S = 60.0      # stuck longer than this: the task fails
STEP_KINDS = ("move_to", "pick", "drop", "charge")


class TaskError(Exception):
    """A running task can't continue; the message is the reason given to the agent."""


class Robot:
    def __init__(self, spec: dict, cell: Cell, index: int):
        self.id: str = spec["id"]
        self.index = index
        self.cell: Cell = cell
        self.next_cell: Cell | None = None   # reserved cell the robot is driving into
        self.progress = 0.0                  # metres driven towards next_cell
        self.heading = 0.0                   # radians, 0 = +x, pi/2 = +z
        self.status = "idle"
        self.reason: str | None = None       # why it is broken
        self.battery: float = spec["battery"]
        self.capacity: int = spec["capacity"]
        self.carrying: dict[str, int] = {}
        self.task: dict | None = None
        self.queue: list[dict] = []
        self.path: list[Cell] = []           # cells still to drive, without the current one
        self.wait = 0.0                      # seconds waited for the next cell
        self.timer: int | None = None        # ticks left of the current pick/drop
        self.low_flagged = False
        self.pending_failure: str | None = None

    @property
    def load(self) -> int:
        return sum(self.carrying.values())

    @property
    def free_to_move_aside(self) -> bool:
        return self.status != "broken" and self.task is None and not self.queue


class World:
    def __init__(self, warehouse: dict, scenario: dict | None = None):
        self.warehouse = copy.deepcopy(warehouse)
        self.scenario = scenario
        self.rng = random.Random((scenario or {}).get("seed", 0))  # all randomness comes from here
        self.ticks = 0
        self.t: float = 0.0          # simulated seconds
        self.speed: float = 1.0      # 1, 2, 5, 20
        self.paused: bool = False
        self.grid = Grid(self.warehouse)

        self.slots: dict[str, dict] = {}
        for rack in self.warehouse["racks"]:
            for s in rack["slots"]:
                self.slots[s["id"]] = {"id": s["id"], "sku": s["sku"], "qty": s["qty"],
                                       "rack": rack["id"], "cell": self.grid.cell_of(s["access"])}
        self.skus = {s["id"] for s in self.warehouse.get("skus", [])} | {s["sku"] for s in self.slots.values()}
        self.zones: dict[str, dict] = {}
        for z in self.warehouse["zones"]:
            self.zones[z["id"]] = {"id": z["id"], "type": z["type"],
                                   "cells": self.grid.rect_cells(z["rect"]) - self.grid.static,
                                   "points": [self.grid.cell_of(p) for p in z["points"]]}
        self.chargers: list[Cell] = [p for z in self.zones.values() if z["type"] == "charging" for p in z["points"]]
        access = {s["cell"] for s in self.slots.values()}
        work_points = {p for z in self.zones.values() if z["type"] != "charging" for p in z["points"]}
        self._no_idling = access | work_points              # idle robots leave these cells by themselves
        self._no_parking = self._no_idling | set(self.chargers)

        self.robots: dict[str, Robot] = {}
        self.occ: dict[Cell, str] = {}       # cell -> robot id (current cells and reserved next cells)
        start = (scenario or {}).get("start", {})
        for i, spec in enumerate(self.warehouse["robots"]):
            spec = {**spec, **start.get("robots", {}).get(spec["id"], {})}
            robot = Robot(spec, self.grid.cell_of(spec["at"]), i)
            self.robots[robot.id] = robot
            self.occ[robot.cell] = robot.id
        for slot_id, qty in start.get("slots", {}).items():
            self.slots[slot_id]["qty"] = qty

        self.orders: dict[str, dict] = {}
        self.areas: dict[str, dict] = {}     # blocked areas from events
        self._area_cells: set[Cell] = set()
        self._events: list[dict] = []
        self.event_log: list[dict] = []      # every event of this run (for practice reviews)
        self._task_seq = 0
        self._order_seq = 900
        self._colliding: set[tuple[str, str]] = set()
        self._idle_ticks = 0
        self._robot_ticks = 0
        self._last_resolved_t = 0.0

        self._schedule: list[tuple[float, int, dict]] = []
        if scenario:
            items = [{"type": "order", **o} for o in scenario.get("orders", [])] + list(scenario.get("events", []))
            self._schedule = sorted(((float(e.get("at", 0)), n, e) for n, e in enumerate(items)),
                                    key=lambda item: item[:2])
        self.metrics: dict = {"agent_calls": 0, "tool_calls": 0, "distance_m": 0.0, "collisions": 0,
                              "min_battery": min((r.battery for r in self.robots.values()), default=1.0)}
        self._update_metrics()

    # ------------------------------------------------------------------ tick

    def tick(self) -> None:
        """Advance 0.1 simulated seconds."""
        while self._schedule and self._schedule[0][0] <= self.t + 1e-9:
            self.inject(self._schedule.pop(0)[2])
        for robot in self.robots.values():
            self._step(robot)
        self._check_collisions()
        self.ticks += 1
        self.t = self.ticks / 10
        self._update_metrics()

    def _step(self, r: Robot) -> None:
        if r.status == "broken":
            return
        self._robot_ticks += 1
        if r.next_cell is not None:                      # driving between two cells
            self._drain(r, DRAIN_WORK)
            r.progress += DRIVE_SPEED * TICK
            if r.progress >= self.grid.cell - 1e-9:
                del self.occ[r.cell]
                r.cell, r.next_cell = r.next_cell, None
                r.progress -= self.grid.cell             # carried into the next move
                self.metrics["distance_m"] += self.grid.cell
                if r.path and r.path[0] == r.cell:
                    r.path.pop(0)
                if r.pending_failure:
                    self._break(r, r.pending_failure)
            return
        carry, r.progress = max(r.progress, 0.0), 0.0
        if r.battery <= 0:
            self._break(r, "battery")
            return
        if r.task is None and r.queue:
            r.task = r.queue.pop(0)
        task = r.task
        if task is None:
            r.status = "idle"
            self._idle_ticks += 1
            self._drain(r, DRAIN_IDLE)
            if r.cell in self._no_idling:
                self._move_aside(r)
            return
        step = task["steps"][task["i"]]
        try:
            goal = self._goal(r, task, step)
            if goal is None:                             # no free point right now
                self._waiting(r, task)
            elif goal != r.cell:
                self._drive(r, task, goal, carry)
            else:
                r.path, r.wait, task["stuck"] = [], 0.0, 0.0
                self._work(r, task, step)
        except TaskError as exc:
            self._fail_task(r, str(exc))

    def _drain(self, r: Robot, per_second: float) -> None:
        r.battery = max(0.0, r.battery - per_second * TICK)
        if r.battery >= BATTERY_LOW:
            r.low_flagged = False
        elif not r.low_flagged:
            r.low_flagged = True
            tasks = ([r.task] if r.task else []) + r.queue
            if not any(s["do"] == "charge" for t in tasks for s in t["steps"]):
                self._event("battery_low", robot=r.id, battery=round(r.battery, 3))

    # ------------------------------------------------------- where a step happens

    def _goal(self, r: Robot, task: dict, step: dict) -> Cell | None:
        """The cell where this step happens (r.cell if the robot is already there), or None to wait."""
        do = step["do"]
        if do == "pick":
            slot = self.slots[step["slot"]]
            if self._at_slot(r, slot):
                return r.cell
        elif do == "drop":
            if self._drop_zone(r.cell):
                return r.cell
        elif do == "charge":
            if r.cell in self.chargers:
                return r.cell
        goal = task["goal"]
        if goal is not None and not self._held_by_broken(goal, r):
            return goal
        if do == "move_to":
            target = step["target"]
            if isinstance(target, str) and target in self.slots:
                goal = self._slot_cell(r, self.slots[target])
            elif isinstance(target, str):
                goal = self._zone_cell(r, self.zones[target])
            else:
                goal = self.grid.cell_of(target)
        elif do == "pick":
            goal = self._slot_cell(r, slot)
        elif do == "drop":
            order = self.orders.get(task["order"] or "")
            if order is None:
                raise TaskError("drop outside a packing or dock zone: add a move_to to a zone before the drop")
            goal = self._zone_cell(r, self.zones[order["to"]])
        else:  # charge
            zone = next((z for z in self.zones.values() if z["type"] == "charging"), None)
            if zone is None:
                raise TaskError("this warehouse has no charging zone")
            goal = self._zone_cell(r, zone)
        task["goal"] = goal
        return goal

    def _held_by_broken(self, cell: Cell, r: Robot) -> bool:
        holder = self.occ.get(cell)
        return holder is not None and holder != r.id and self.robots[holder].status == "broken"

    def _at_slot(self, r: Robot, slot: dict) -> bool:
        if r.cell == slot["cell"]:
            return True
        near = abs(r.cell[0] - slot["cell"][0]) + abs(r.cell[1] - slot["cell"][1]) == 1
        return near and self._held_by_broken(slot["cell"], r)   # a broken robot stands on the access point

    def _slot_cell(self, r: Robot, slot: dict) -> Cell:
        c = slot["cell"]
        if not self._held_by_broken(c, r):
            return c
        options = [(c[0] + di, c[1] + dj) for di, dj in NEIGHBOURS]
        options = [n for n in options if self.grid.free(n) and n not in self._area_cells
                   and not self._held_by_broken(n, r)]
        if not options:
            raise TaskError(f"slot {slot['id']} can't be reached: a broken robot stands on its access point")
        return min(options, key=lambda n: (abs(n[0] - r.cell[0]) + abs(n[1] - r.cell[1]), n))

    def _drop_zone(self, cell: Cell) -> dict | None:
        return next((z for z in self.zones.values()
                     if z["type"] in ("packing", "dock") and cell in z["cells"]), None)

    def _zone_cell(self, r: Robot, zone: dict) -> Cell | None:
        """First free point of the zone. Packing/dock zones fall back to any free cell inside."""
        taken = {c for c, rid in self.occ.items() if rid != r.id}
        taken |= {o.task["goal"] for o in self.robots.values() if o is not r and o.task and o.task["goal"]}
        for p in zone["points"]:
            if p not in taken:
                return p
        if zone["type"] == "charging":
            for p in zone["points"]:                     # ask a parked robot to make room
                holder = self.robots.get(self.occ.get(p, ""))
                if holder and holder.free_to_move_aside and holder.next_cell is None:
                    self._move_aside(holder)
                    return p
            return None
        first = zone["points"][0]
        cells = [c for c in zone["cells"] if c not in taken and c not in self._area_cells]
        return min(cells, key=lambda c: (abs(c[0] - first[0]) + abs(c[1] - first[1]), c), default=None)

    # ------------------------------------------------------------- driving

    def _plan(self, r: Robot, goal: Cell, avoid_robots: bool = False) -> list[Cell] | None:
        if avoid_robots:
            blocked = {c for c, rid in self.occ.items() if rid != r.id}
            return self.grid.astar(r.cell, goal, blocked, self._area_cells)
        others = [o for o in self.robots.values() if o is not r]
        # First try a route around every robot that is standing still (parked, working, broken).
        standing = {o.cell for o in others if o.next_cell is None and o.status != "waiting"}
        path = self.grid.astar(r.cell, goal, standing, self._area_cells) if goal not in standing else None
        if path is None:
            broken = {o.cell for o in others if o.status == "broken"}
            path = self.grid.astar(r.cell, goal, broken, self._area_cells)
        return path

    def _waiting(self, r: Robot, task: dict) -> None:
        r.status = "waiting"
        self._drain(r, DRAIN_IDLE)
        task["stuck"] += TICK
        if task["stuck"] > WAIT_GIVE_UP_S:
            raise TaskError(f"stuck for {WAIT_GIVE_UP_S:.0f} s: no free point or no way through")

    def _drive(self, r: Robot, task: dict, goal: Cell, carry: float) -> None:
        if not r.path or r.path[-1] != goal:
            path = self._plan(r, goal)
            if path is None:
                raise TaskError(f"no path to {self._step_label(task)}")
            r.path = path[1:]
        nxt = r.path[0]
        holder = self.occ.get(nxt)
        if holder is None:                               # reserve the next cell, then move
            self.occ[nxt] = r.id
            r.next_cell, r.progress, r.status = nxt, carry + DRIVE_SPEED * TICK, "moving"
            r.heading = math.atan2(nxt[1] - r.cell[1], nxt[0] - r.cell[0])
            r.wait, task["stuck"] = 0.0, 0.0
            self._drain(r, DRAIN_WORK)
            return
        self._waiting(r, task)
        r.wait += TICK
        # Robots replan at slightly different moments, so two robots facing each other
        # don't both sidestep the same way.
        if r.wait <= WAIT_REPLAN_S + 0.7 * r.index:
            return
        r.wait = 0.0
        other = self.robots[holder]
        if other.free_to_move_aside and other.next_cell is None:
            self._move_aside(other, avoid=r.path)
            return
        goal_holder = self.robots.get(self.occ.get(goal, ""))
        if goal_holder is not None and goal_holder is not r:
            if goal_holder.free_to_move_aside and goal_holder.next_cell is None:
                self._move_aside(goal_holder, avoid=r.path)
            task["goal"] = None                          # zones: pick another free cell
            return
        path = self._plan(r, goal, avoid_robots=True)
        if path:
            r.path = path[1:]

    def _move_aside(self, r: Robot, avoid=()) -> None:
        """Send an idle robot to the nearest cell where it is in nobody's way."""
        bad = self._no_parking | set(avoid) | {o.task["goal"] for o in self.robots.values() if o.task}
        seen, queue = {r.cell}, deque([r.cell])
        while queue:
            cur = queue.popleft()
            if cur != r.cell and cur not in bad:
                x, z = self.grid.center(cur)
                r.task = {"id": "aside", "robot": r.id, "order": None, "internal": True, "i": 0,
                          "goal": None, "stuck": 0.0, "steps": [{"do": "move_to", "target": [x, z]}]}
                return
            for di, dj in NEIGHBOURS:
                n = (cur[0] + di, cur[1] + dj)
                if n not in seen and self.grid.free(n) and n not in self._area_cells and n not in self.occ:
                    seen.add(n)
                    queue.append(n)

    # ---------------------------------------------------------------- work

    def _work(self, r: Robot, task: dict, step: dict) -> None:
        do = step["do"]
        if do == "move_to":
            self._advance(r, task)
        elif do == "pick":
            slot, qty = self.slots[step["slot"]], step["qty"]
            if slot["qty"] < qty:
                raise TaskError(f"slot {slot['id']} holds only {slot['qty']} × {slot['sku']}, wanted {qty}")
            if r.load + qty > r.capacity:
                raise TaskError(f"picking {qty} would exceed capacity {r.capacity} (carrying {r.load})")
            if self._run_timer(r, "picking", PICK_BASE_S + PICK_PER_ITEM_S * qty):
                before = slot["qty"]
                slot["qty"] -= qty
                r.carrying[slot["sku"]] = r.carrying.get(slot["sku"], 0) + qty
                if slot["qty"] < STOCK_LOW and (before >= STOCK_LOW or slot["qty"] == 0):
                    self._event("stock_low", slot=slot["id"], sku=slot["sku"], qty=slot["qty"])
                self._advance(r, task)
        elif do == "drop":
            if self._run_timer(r, "dropping", DROP_S):
                self._deliver(r, task, self._drop_zone(r.cell))
                self._advance(r, task)
        else:  # charge
            r.status = "charging"
            r.battery = min(1.0, r.battery + CHARGE_RATE * TICK)
            if r.battery >= BATTERY_LOW:
                r.low_flagged = False
            if r.battery >= CHARGE_TO:
                self._advance(r, task)

    def _run_timer(self, r: Robot, status: str, seconds: float) -> bool:
        """Counts a pick/drop down; True on the tick it completes."""
        if r.timer is None:
            r.timer = round(seconds / TICK)
        r.status = status
        self._drain(r, DRAIN_WORK)
        r.timer -= 1
        if r.timer > 0:
            return False
        r.timer = None
        return True

    def _deliver(self, r: Robot, task: dict, zone: dict) -> None:
        """Put everything down. In a packing zone the items are credited to orders for that zone."""
        credited: dict[str, dict[str, int]] = {}
        if zone["type"] == "packing":
            waiting = [o for o in self.orders.values() if o["to"] == zone["id"] and o["status"] != "done"]
            waiting.sort(key=lambda o: (o["id"] != task["order"], o["priority"] != "urgent", o["created"]))
            for sku in list(r.carrying):
                for order in waiting:
                    need = sum(l["qty"] for l in order["lines"] if l["sku"] == sku) - order["delivered"].get(sku, 0)
                    give = min(need, r.carrying[sku])
                    if give > 0:
                        order["delivered"][sku] += give
                        r.carrying[sku] -= give
                        credited.setdefault(order["id"], {})[sku] = give
        task["delivered"] = credited
        task["uncredited"] = {sku: n for sku, n in r.carrying.items() if n > 0}
        r.carrying = {}
        for order_id in credited:
            self._refresh_order(order_id)

    def _advance(self, r: Robot, task: dict) -> None:
        task["i"] += 1
        task["goal"] = None
        if task["i"] < len(task["steps"]):
            return
        r.task = None
        if task["internal"]:
            return
        self._refresh_order(task["order"])
        extra = {k: task[k] for k in ("delivered", "uncredited") if task.get(k)}
        self._event("task_done", robot=r.id, task=task["id"], order=task["order"], **extra)
        if not r.queue:
            r.status = "idle"
            self._event("robot_idle", robot=r.id, battery=round(r.battery, 3))

    def _stop(self, r: Robot) -> tuple[dict | None, list[str]]:
        """Take the current task and the queue off a robot. Returns (real task or None, dropped queue ids)."""
        task, queued = r.task, r.queue
        r.task, r.queue, r.path, r.timer, r.wait = None, [], [], None, 0.0
        if task and task["internal"]:
            task = None
        for t in ([task] if task else []) + queued:
            self._refresh_order(t["order"])
        return task, [t["id"] for t in queued]

    def _fail_task(self, r: Robot, reason: str) -> None:
        task, queued = self._stop(r)
        r.status = "idle"
        if task:
            self._event("task_failed", robot=r.id, task=task["id"], order=task["order"], reason=reason,
                        step=self._step_label(task), carrying=dict(r.carrying), cancelled_queued=queued)

    def _break(self, r: Robot, reason: str) -> None:
        task, queued = self._stop(r)
        r.status, r.reason, r.pending_failure = "broken", reason, None
        for other in self.robots.values():
            other.path = []                              # everyone plans around the broken robot
        self._event("robot_failure", robot=r.id, reason=reason, task=task["id"] if task else None,
                    order=task["order"] if task else None, carrying=dict(r.carrying), cancelled_queued=queued)

    @staticmethod
    def _step_label(task: dict) -> str:
        step = task["steps"][min(task["i"], len(task["steps"]) - 1)]
        detail = step.get("target") or step.get("slot") or ""
        return f"step {task['i'] + 1}/{len(task['steps'])} {step['do']} {detail}".strip()

    # ------------------------------------------------------ orders and events

    def _event(self, type_: str, **data) -> None:
        event = {"type": type_, "t": round(self.t, 1), **data}
        self._events.append(event)
        self.event_log.append(event)

    def _refresh_order(self, order_id: str | None) -> None:
        order = self.orders.get(order_id or "")
        if order is None or order["status"] == "done":
            return
        if all(order["delivered"].get(l["sku"], 0) >= self._line_qty(order, l["sku"]) for l in order["lines"]):
            was_short = order["status"] == "short"
            order["status"] = "done"
            if not was_short:
                order["resolved_at"] = round(self.t, 1)
                self._last_resolved_t = self.t
            self._event("order_done", order=order["id"])
        elif order["status"] != "short":
            active = any(t["order"] == order["id"] for r in self.robots.values()
                         for t in ([r.task] if r.task else []) + r.queue)
            order["status"] = "in_progress" if active else "open"

    @staticmethod
    def _line_qty(order: dict, sku: str) -> int:
        return sum(l["qty"] for l in order["lines"] if l["sku"] == sku)

    def _create_order(self, spec: dict) -> None:
        order_id = spec.get("id")
        if not order_id:
            self._order_seq += 1
            order_id = f"O-{self._order_seq}"
        if order_id in self.orders:
            raise ValueError(f"order {order_id} already exists")
        lines = [{"sku": l["sku"], "qty": int(l["qty"])} for l in spec.get("lines", [])]
        if not lines or any(l["qty"] < 1 for l in lines):
            raise ValueError("an order needs lines with qty >= 1")
        for line in lines:
            if line["sku"] not in self.skus:
                raise ValueError(f"unknown SKU {line['sku']!r}")
        zone = self.zones.get(spec.get("to", ""))
        if zone is None or zone["type"] != "packing":
            raise ValueError(f"order target {spec.get('to')!r} is not a packing zone")
        priority = spec.get("priority", "normal")
        self.orders[order_id] = {"id": order_id, "lines": lines, "to": zone["id"], "priority": priority,
                                 "status": "open", "delivered": {l["sku"]: 0 for l in lines},
                                 "created": round(self.t, 1), "resolved_at": None}
        self._event("order_created", order=order_id, lines=lines, to=zone["id"], priority=priority)

    def _check_collisions(self) -> None:
        seen: dict[Cell, str] = {}
        now: set[tuple[str, str]] = set()
        for r in self.robots.values():
            if r.cell in seen:
                now.add((seen[r.cell], r.id))
            seen[r.cell] = r.id
        self.metrics["collisions"] += len(now - self._colliding)
        self._colliding = now

    def _update_metrics(self) -> None:
        m = self.metrics
        total = len(self.orders)
        resolved = sum(o["status"] in ("done", "short") for o in self.orders.values())
        m["orders_total"], m["orders_resolved"] = total, resolved
        m["resolved"] = round(resolved / total, 3) if total else 0.0
        waiting_for_more = resolved < total or any(e["type"] == "order" for _, _, e in self._schedule)
        m["sim_time"] = round(self.t if waiting_for_more else self._last_resolved_t, 1)
        m["distance_m"] = round(m["distance_m"], 2)
        m["idle_share"] = round(self._idle_ticks / self._robot_ticks, 3) if self._robot_ticks else 0.0
        m["min_battery"] = round(min([m["min_battery"]] + [r.battery for r in self.robots.values()]), 4)

    # ------------------------------------------------- interface (SPEC §11)

    def snapshot(self) -> dict:
        """Payload of the "state" message (SPEC §8), without "type"."""
        robots = []
        for r in self.robots.values():
            x, z = self.grid.center(r.cell)
            if r.next_cell is not None:
                nx, nz = self.grid.center(r.next_cell)
                f = min(1.0, r.progress / self.grid.cell)
                x, z = x + (nx - x) * f, z + (nz - z) * f
            task = r.task if r.task and not r.task["internal"] else None
            robots.append({"id": r.id, "x": round(x, 3), "z": round(z, 3), "heading": round(r.heading, 3),
                           "status": r.status, "battery": round(r.battery, 4), "carrying": dict(r.carrying),
                           "capacity": r.capacity, "task": task["id"] if task else None,
                           "order": task["order"] if task else None, "reason": r.reason})
        return {"t": self.t, "speed": self.speed, "paused": self.paused, "robots": robots,
                "slots": {s["id"]: s["qty"] for s in self.slots.values()},
                "orders": [copy.deepcopy(o) for o in self.orders.values()],
                "blocked": [{"id": a["id"], "rect": a["rect"]} for a in self.areas.values()],
                "metrics": dict(self.metrics)}

    def summary(self) -> dict:
        """Compact state for the agent's get_state tool."""
        robots = []
        for r in self.robots.values():
            x, z = self.grid.center(r.next_cell or r.cell)
            task = r.task if r.task and not r.task["internal"] else None
            info = {"id": r.id, "status": r.status, "cell": list(r.next_cell or r.cell), "pos": [x, z],
                    "battery": round(r.battery, 2), "carrying": dict(r.carrying), "capacity": r.capacity,
                    "task": {"id": task["id"], "order": task["order"], "step": self._step_label(task)} if task else None,
                    "queued": len(r.queue)}
            if r.reason:
                info["reason"] = r.reason
            robots.append(info)
        open_orders = [{"id": o["id"], "lines": o["lines"], "to": o["to"], "priority": o["priority"],
                        "status": o["status"], "delivered": dict(o["delivered"]), "age_s": round(self.t - o["created"], 1)}
                       for o in self.orders.values() if o["status"] in ("open", "in_progress")]
        return {"t": self.t, "robots": robots, "orders": open_orders,
                "resolved_orders": {o["id"]: o["status"] for o in self.orders.values()
                                    if o["status"] in ("done", "short")},
                "blocked": [{"id": a["id"], "rect": a["rect"]} for a in self.areas.values()],
                "chargers": [{"pos": list(self.grid.center(p)), "robot": self.occ.get(p)} for p in self.chargers],
                "zones": {z["id"]: z["type"] for z in self.zones.values()},
                "slots": {s["id"]: [s["sku"], s["qty"]] for s in self.slots.values()}}

    def find_sku(self, sku: str) -> list[dict]:
        """[{"slot", "qty", "distances": {robot_id: metres}}] (None = broken or no path)."""
        if sku not in self.skus:
            raise ValueError(f"unknown SKU {sku!r}; known: {', '.join(sorted(self.skus))}")
        broken = {r.cell for r in self.robots.values() if r.status == "broken"}
        result = []
        for slot in self.slots.values():
            if slot["sku"] != sku:
                continue
            distances = {}
            for r in self.robots.values():
                path = None if r.status == "broken" else self.grid.astar(
                    r.next_cell or r.cell, slot["cell"], broken - {slot["cell"]}, self._area_cells)
                distances[r.id] = round((len(path) - 1) * self.grid.cell, 1) if path else None
            result.append({"slot": slot["id"], "qty": slot["qty"], "distances": distances})
        return result

    def _robot(self, robot: str, usable: bool = True) -> Robot:
        r = self.robots.get(robot)
        if r is None:
            raise ValueError(f"unknown robot {robot!r}; robots: {', '.join(self.robots)}")
        if usable and r.status == "broken":
            raise ValueError(f"robot {robot} is broken ({r.reason}) and can't take tasks")
        return r

    def _queue(self, r: Robot, steps: list[dict], order: str | None) -> str:
        self._task_seq += 1
        task = {"id": f"T-{self._task_seq}", "robot": r.id, "order": order, "steps": steps,
                "internal": False, "i": 0, "goal": None, "stuck": 0.0}
        if r.task and r.task["internal"]:                # a robot that was only making room
            r.task, r.path = None, []
        r.queue.append(task)
        self._refresh_order(order)
        return task["id"]

    def assign_task(self, robot: str, steps: list[dict], order: str | None = None) -> str:
        """Returns the task id; raises ValueError("clear reason") if invalid."""
        r = self._robot(robot)
        if order is not None:
            if order not in self.orders:
                raise ValueError(f"unknown order {order!r}; orders: {', '.join(self.orders) or 'none'}")
            if self.orders[order]["status"] == "done":
                raise ValueError(f"order {order} is already done")
        if not isinstance(steps, list) or not steps:
            raise ValueError("steps must be a non-empty list")
        busy = (r.task is not None and not r.task["internal"]) or bool(r.queue)
        load = 0 if busy else r.load
        planned: dict[str, int] = {}
        clean = []
        for n, step in enumerate(steps, 1):
            if not isinstance(step, dict) or step.get("do") not in STEP_KINDS:
                raise ValueError(f"step {n}: 'do' must be one of {', '.join(STEP_KINDS)}")
            do = step["do"]
            if do == "move_to":
                target = step.get("target")
                if isinstance(target, str):
                    if target not in self.slots and target not in self.zones:
                        raise ValueError(f"step {n}: unknown target {target!r}; use a slot id, a zone id "
                                         f"({', '.join(self.zones)}) or [x, z]")
                elif (isinstance(target, (list, tuple)) and len(target) == 2
                      and all(isinstance(v, (int, float)) for v in target)):
                    target = [float(target[0]), float(target[1])]
                    if not self.grid.free(self.grid.cell_of(target)):
                        raise ValueError(f"step {n}: {target} is outside the floor or inside a rack/obstacle")
                else:
                    raise ValueError(f"step {n}: move_to needs 'target': a slot id, a zone id or [x, z]")
                clean.append({"do": do, "target": target})
            elif do == "pick":
                slot = self.slots.get(step.get("slot"))
                if slot is None:
                    raise ValueError(f"step {n}: unknown slot {step.get('slot')!r}; use find_sku to get slot ids")
                if step.get("sku") not in (None, slot["sku"]):
                    raise ValueError(f"step {n}: slot {slot['id']} holds {slot['sku']}, not {step['sku']}")
                qty = step.get("qty", 1)
                if not isinstance(qty, int) or isinstance(qty, bool) or qty < 1:
                    raise ValueError(f"step {n}: qty must be a whole number >= 1")
                load += qty
                if load > r.capacity:
                    raise ValueError(f"step {n}: {robot} would carry {load} items but its capacity is {r.capacity}; "
                                     "split the work over several trips or robots")
                planned[slot["id"]] = planned.get(slot["id"], 0) + qty
                if planned[slot["id"]] > slot["qty"]:
                    raise ValueError(f"step {n}: slot {slot['id']} holds only {slot['qty']} × {slot['sku']}")
                clean.append({"do": do, "slot": slot["id"], "sku": slot["sku"], "qty": qty})
            else:
                load = 0 if do == "drop" else load
                clean.append({"do": do})
        return self._queue(r, clean, order)

    def cancel_task(self, robot: str) -> None:
        """Stops the robot's task (and anything queued). Carried items stay on the robot."""
        r = self._robot(robot, usable=False)
        if r.status != "broken":
            self._stop(r)
            if r.next_cell is None:
                r.status = "idle"

    def send_to_charge(self, robot: str) -> str:
        """Queues a task: drive to a free charger and charge up to 90%. Returns the task id."""
        r = self._robot(robot)
        zone = next((z for z in self.zones.values() if z["type"] == "charging"), None)
        if zone is None:
            raise ValueError("this warehouse has no charging zone")
        return self._queue(r, [{"do": "move_to", "target": zone["id"]}, {"do": "charge"}], None)

    def report_shortage(self, order: str, note: str) -> None:
        """Marks the order `short`. Only allowed once everything that exists has been delivered."""
        o = self.orders.get(order)
        if o is None:
            raise ValueError(f"unknown order {order!r}; orders: {', '.join(self.orders) or 'none'}")
        if o["status"] in ("done", "short"):
            raise ValueError(f"order {order} is already {o['status']}")
        missing = False
        for line in o["lines"]:
            sku = line["sku"]
            need = self._line_qty(o, sku) - o["delivered"].get(sku, 0)
            if need <= 0:
                continue
            missing = True
            in_stock = sum(s["qty"] for s in self.slots.values() if s["sku"] == sku)
            on_robots = sum(r.carrying.get(sku, 0) for r in self.robots.values() if r.status != "broken")
            if in_stock or on_robots:
                raise ValueError(
                    f"order {order} still needs {need} × {sku} and {in_stock} are in stock, {on_robots} on robots: "
                    "deliver what exists first, then call report_shortage again")
        if not missing:
            raise ValueError(f"order {order} has nothing missing")
        o["status"], o["note"], o["resolved_at"] = "short", note, round(self.t, 1)
        self._last_resolved_t = self.t
        self._event("order_short", order=order, note=note, delivered=dict(o["delivered"]))
        self._update_metrics()

    def inject(self, event: dict) -> None:
        """Any scenario event (SPEC §6), e.g. from a UI button. Also {"type": "order", ...} for a new order."""
        kind = event.get("type")
        if kind == "robot_failure":
            r = self._robot(event.get("robot"), usable=False)
            if r.status == "broken":
                return
            if r.next_cell is not None:
                r.pending_failure = event.get("reason", "failure")   # breaks when it reaches the next cell
            else:
                self._break(r, event.get("reason", "failure"))
        elif kind == "block_area":
            rect = event.get("rect")
            if not (isinstance(rect, (list, tuple)) and len(rect) == 4):
                raise ValueError("block_area needs 'rect': [x, z, w, d]")
            area_id = event.get("id") or f"area-{len(self.areas) + 1}"
            self.areas[area_id] = {"id": area_id, "rect": list(rect),
                                   "cells": self.grid.rect_cells(rect) - self.grid.static}
            self._areas_changed()
            self._event("area_blocked", id=area_id, rect=list(rect))
        elif kind == "unblock_area":
            if self.areas.pop(event.get("id"), None) is None:
                raise ValueError(f"no blocked area {event.get('id')!r}")
            self._areas_changed()
            self._event("area_unblocked", id=event["id"])
        elif kind == "order":
            self._create_order(event)
        else:
            raise ValueError(f"unknown event type {kind!r}; use robot_failure, block_area, unblock_area or order")

    def _areas_changed(self) -> None:
        self._area_cells = {c for a in self.areas.values() for c in a["cells"]}
        for r in self.robots.values():
            r.path = []
            if r.task:
                r.task["goal"] = None

    def pop_events(self) -> list[dict]:
        """Sim events since the last call, each {"type", "t", ...}."""
        events, self._events = self._events, []
        return events
