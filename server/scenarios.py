"""Load/run scenarios, metrics, score (SPEC §6/§7).

The World (sim.py) releases a scenario's orders and events at their `at` time and tracks the
live metrics. This module decides when a run is over, checks the success conditions, computes
the score and builds the "run_result" message. It also has a built-in greedy strategy (no AI),
so scenarios can be tested without the agent:  python -m server.scenarios [scenario-id ...]
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

from server.sim import World

DATA = Path(__file__).resolve().parent.parent / "data"
RESOLVED = ("done", "short")


def load_scenarios() -> dict[str, dict]:
    """All scenarios from data/scenarios.json, by id."""
    return {s["id"]: s for s in json.loads((DATA / "scenarios.json").read_text())["scenarios"]}


def finished(world: World, scenario: dict) -> bool:
    """A run ends when every order of the scenario is resolved, or at the time limit."""
    if world.t >= scenario["time_limit"]:
        return True
    ids = [o["id"] for o in scenario.get("orders", [])]
    return all(i in world.orders and world.orders[i]["status"] in RESOLVED for i in ids)


def evaluate(world: World, scenario: dict) -> dict:
    """Final metrics (SPEC §7 keys), the success checks and the 0–100 score of a run."""
    success = scenario.get("success", {})
    ids = [o["id"] for o in scenario.get("orders", [])]
    orders = [world.orders[i] for i in ids if i in world.orders]
    resolved = [o for o in orders if o["status"] in RESOLVED]
    share = len(resolved) / len(ids) if ids else 1.0
    all_resolved = len(resolved) == len(ids)
    sim_time = max((o["resolved_at"] for o in resolved), default=0.0) if all_resolved else world.t
    battery_limit = success.get("min_battery", 0.0)

    checks = {}
    if "all_orders_resolved_by" in success:
        checks["all_orders_resolved_by"] = all_resolved and sim_time <= success["all_orders_resolved_by"]
    if "max_collisions" in success:
        checks["max_collisions"] = world.metrics["collisions"] <= success["max_collisions"]
    if "min_battery" in success:
        checks["min_battery"] = world.metrics["min_battery"] >= battery_limit
    if "urgent_done_by" in success:
        urgent = [i for i in ids if next(o for o in scenario["orders"] if o["id"] == i).get("priority") == "urgent"]
        checks["urgent_done_by"] = all(
            i in world.orders and world.orders[i]["status"] in RESOLVED
            and world.orders[i]["resolved_at"] <= success["urgent_done_by"] for i in urgent)

    time_bonus = max(0.0, 1 - sim_time / scenario["time_limit"])
    score = (60 * share + 20 * time_bonus + 10 * (world.metrics["collisions"] == 0)
             + 10 * (world.metrics["min_battery"] >= battery_limit))
    metrics = {
        "resolved": round(share, 3),
        "orders_resolved": len(resolved), "orders_total": len(ids),
        "orders_short": sum(o["status"] == "short" for o in resolved),
        "sim_time": round(sim_time, 1),
        "distance_m": world.metrics["distance_m"],
        "idle_share": world.metrics["idle_share"],
        "collisions": world.metrics["collisions"],
        "min_battery": world.metrics["min_battery"],
        "agent_calls": world.metrics["agent_calls"],
        "tool_calls": world.metrics["tool_calls"],
        "passed": all(checks.values()),
    }
    return {"metrics": metrics, "score": round(score, 1), "passed": metrics["passed"], "checks": checks}


def run_result(world: World, scenario: dict, run: int = 1, mode: str = "live",
               strategy: str = "agent", playbook_diff: str = "") -> dict:
    """The "run_result" message (SPEC §8)."""
    return {"type": "run_result", "scenario": scenario["id"], "title": scenario.get("title", scenario["id"]),
            "run": run, "mode": mode, "strategy": strategy, **evaluate(world, scenario),
            "playbook_diff": playbook_diff}


# ---------------------------------------------------------------- built-in strategy (no AI)

def greedy_step(world: World, events: list[dict]) -> None:
    """Simple fallback strategy: the closest idle robot takes the next open order.

    Urgent orders first; a robot fetches as much of one order as it can carry; robots with a low
    battery go to charge; an order is reported short once nothing more can be delivered for it.
    """
    for event in events:
        if event["type"] == "battery_low" and world.robots[event["robot"]].status != "broken":
            world.send_to_charge(event["robot"])
    orders = sorted((o for o in world.orders.values() if o["status"] == "open"),
                    key=lambda o: (o["priority"] != "urgent", o["created"]))
    for order in orders:
        idle = [r for r in world.robots.values()
                if r.status != "broken" and r.free_to_move_aside and r.battery > 0.25]
        if not idle:
            return
        capacity = max(r.capacity for r in idle)
        picks, load, first = [], 0, None
        for line in order["lines"]:
            need = line["qty"] - order["delivered"].get(line["sku"], 0)
            for found in world.find_sku(line["sku"]):
                qty = min(need, found["qty"], capacity - load)
                if qty > 0:
                    picks.append({"do": "pick", "slot": found["slot"], "qty": qty})
                    first = first or found
                    need, load = need - qty, load + qty
        if not picks:
            try:
                world.report_shortage(order["id"], "no stock left for the missing items")
            except ValueError:
                pass                                     # still on its way; try again later
            continue
        robots = [r for r in idle if r.capacity >= load and first["distances"][r.id] is not None]
        if not robots:
            continue
        robot = min(robots, key=lambda r: (first["distances"][r.id], r.id))
        if robot.load:                                   # leftovers from a failed task
            picks.insert(0, {"do": "drop"})
        try:
            world.assign_task(robot.id, picks + [{"do": "drop"}], order["id"])
        except ValueError:
            pass


def run_headless(warehouse: dict, scenario: dict,
                 strategy: Callable[[World, list[dict]], None] = greedy_step) -> tuple[World, dict]:
    """Run one scenario to the end without a server or the agent. Returns (world, run_result)."""
    world = World(warehouse, scenario)
    while not finished(world, scenario):
        world.tick()
        events = world.pop_events()
        if events or world.ticks % 10 == 0:
            strategy(world, events)
    return world, run_result(world, scenario, strategy="greedy")


if __name__ == "__main__":
    import sys

    warehouse = json.loads((DATA / "warehouse.json").read_text())
    scenarios = load_scenarios()
    for scenario_id in sys.argv[1:] or scenarios:
        world, result = run_headless(warehouse, scenarios[scenario_id])
        print(f"{scenario_id}: score {result['score']}, passed {result['passed']} {result['checks']}")
        print(f"  {result['metrics']}")
        for event in world.event_log:
            if event["type"] in ("robot_failure", "task_failed", "order_short", "area_blocked"):
                print(f"  {event}")
