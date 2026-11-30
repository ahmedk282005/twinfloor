"""Scenario runs with the built-in greedy strategy (no agent), success checks and score."""
import json
from pathlib import Path

from server.scenarios import evaluate, finished, load_scenarios, run_headless
from server.sim import World

WAREHOUSE = json.loads((Path(__file__).parent.parent / "data" / "warehouse.json").read_text())
SCENARIOS = load_scenarios()


def test_all_sample_scenarios_pass_with_the_greedy_strategy():
    assert list(SCENARIOS) == ["morning-orders", "robot-breakdown", "blocked-aisle", "low-battery", "rush-hour"]
    for scenario in SCENARIOS.values():
        world, result = run_headless(WAREHOUSE, scenario)
        assert result["passed"] and result["metrics"]["collisions"] == 0, scenario["id"]
        assert result["metrics"]["resolved"] == 1.0 and 60 < result["score"] <= 100


def test_robot_breakdown_reassigns_the_work():
    world, result = run_headless(WAREHOUSE, SCENARIOS["robot-breakdown"])
    failure = next(e for e in world.event_log if e["type"] == "robot_failure")
    assert failure["robot"] == "bot-2" and failure["order"] is not None
    assert world.robots["bot-2"].status == "broken"
    assert world.orders[failure["order"]]["status"] == "done"      # another robot took it over
    assert result == run_headless(WAREHOUSE, SCENARIOS["robot-breakdown"])[1]   # deterministic


def test_rush_hour_shortage():
    world, result = run_headless(WAREHOUSE, SCENARIOS["rush-hour"])
    assert world.orders["O-507"]["status"] == "short" and world.orders["O-507"]["delivered"] == {"SKU-PUR": 4}
    assert result["metrics"]["orders_short"] == 1 and result["checks"]["urgent_done_by"]


def test_doing_nothing_scores_low_and_fails():
    scenario = SCENARIOS["morning-orders"]
    world, result = run_headless(WAREHOUSE, scenario, strategy=lambda world, events: None)
    assert world.t == scenario["time_limit"]
    assert result["score"] == 20.0 and not result["passed"]         # only the collision and battery points
    assert result["checks"] == {"all_orders_resolved_by": False, "max_collisions": True, "min_battery": True}


def test_score_formula():
    scenario = SCENARIOS["low-battery"]                             # time limit 360, battery limit 0.02
    world = World(WAREHOUSE, scenario)
    for _ in range(900):
        world.tick()
    assert not finished(world, scenario)
    for order in world.orders.values():                             # pretend 2 of 3 were resolved
        if order["id"] != "O-403":
            order["status"], order["resolved_at"] = "done", 80.0
    result = evaluate(world, scenario)
    assert result["metrics"]["resolved"] == 0.667 and result["metrics"]["sim_time"] == 90.0
    assert result["score"] == round(60 * 2 / 3 + 20 * (1 - 90 / 360) + 10 + 10, 1)
    world.metrics["min_battery"], world.metrics["collisions"] = 0.01, 1
    assert evaluate(world, scenario)["score"] == round(60 * 2 / 3 + 20 * (1 - 90 / 360), 1)
