"""Sim rule tests: pick and stock, capacity, battery, charging, one robot per cell, disruptions."""
import json
from pathlib import Path

import pytest

from server.sim import World

WAREHOUSE = json.loads((Path(__file__).parent.parent / "data" / "warehouse.json").read_text())
ORDER = {"type": "order", "id": "O-1", "lines": [{"sku": "SKU-RED", "qty": 3}], "to": "pack-1"}


def run(world, seconds, until=None):
    """Tick for up to `seconds`; checks the one-robot-per-cell rule on every tick."""
    events = []
    for _ in range(int(seconds * 10)):
        world.tick()
        cells = [r.cell for r in world.robots.values()]
        held = cells + [r.next_cell for r in world.robots.values() if r.next_cell]
        assert len(set(held)) == len(held), f"two robots hold one cell at t={world.t}"
        events += world.pop_events()
        if until and until(events):
            break
    return events


def types(events):
    return [e["type"] for e in events]


def fetch(slot, qty, zone="pack-1"):
    return [{"do": "move_to", "target": slot}, {"do": "pick", "slot": slot, "qty": qty},
            {"do": "move_to", "target": zone}, {"do": "drop"}]


def test_snapshot_shape():
    world = World(WAREHOUSE)
    world.tick()
    snap = world.snapshot()
    assert {"t", "speed", "paused", "robots", "slots", "orders", "blocked"} <= set(snap)
    assert snap["t"] == 0.1 and len(snap["robots"]) == 4
    assert {"id", "x", "z", "heading", "status", "battery", "carrying"} <= set(snap["robots"][0])
    assert (snap["robots"][0]["x"], snap["robots"][0]["z"]) == (0.75, 1.25)
    assert snap["slots"]["R1-1"] == 40
    json.dumps(snap), json.dumps(world.summary())


def test_pick_lowers_stock_and_drop_credits_the_order():
    world = World(WAREHOUSE)
    world.inject(ORDER)
    task_id = world.assign_task("bot-1", fetch("R1-1", 3), order="O-1")
    world.tick()
    assert world.orders["O-1"]["status"] == "in_progress"
    events = run(world, 120, until=lambda ev: "task_done" in types(ev))
    assert world.slots["R1-1"]["qty"] == 37
    assert world.orders["O-1"]["status"] == "done" and world.orders["O-1"]["delivered"] == {"SKU-RED": 3}
    assert world.robots["bot-1"].carrying == {}
    done = next(e for e in events if e["type"] == "task_done")
    assert done["task"] == task_id and done["delivered"] == {"O-1": {"SKU-RED": 3}}
    assert {"order_created", "order_done", "robot_idle"} <= set(types(events))
    assert world.metrics["resolved"] == 1.0 and world.metrics["distance_m"] > 15
    run(world, 5)                                        # the idle robot leaves the drop point
    assert world.robots["bot-1"].cell not in world.zones["pack-1"]["points"]


def test_drive_speed_and_pick_time():
    world = World(WAREHOUSE)
    world.assign_task("bot-4", [{"do": "move_to", "target": [3.75, 5.75]}])   # 10 cells = 5 m straight
    run(world, 20, until=lambda ev: "task_done" in types(ev))
    assert world.t == pytest.approx(5 / 1.2, abs=0.25)
    start = world.t
    world.assign_task("bot-4", [{"do": "pick", "slot": "R1-2", "qty": 3}])    # 1 cell away, then 2 s + 3 × 1 s
    run(world, 20, until=lambda ev: "task_done" in types(ev))
    assert world.t - start == pytest.approx(0.5 / 1.2 + 5, abs=0.3)
    assert world.robots["bot-4"].carrying == {"SKU-BLU": 3}


def test_capacity_and_validation_errors():
    world = World(WAREHOUSE)
    with pytest.raises(ValueError, match="capacity"):
        world.assign_task("bot-1", fetch("R1-1", 6))
    with pytest.raises(ValueError, match="capacity"):
        world.assign_task("bot-1", [{"do": "pick", "slot": "R1-1", "qty": 3}, {"do": "pick", "slot": "R1-2", "qty": 3}])
    with pytest.raises(ValueError, match="holds only 2"):
        world.assign_task("bot-1", fetch("R2-4", 3))
    for bad in ([], [{"do": "fly"}], [{"do": "move_to", "target": "nowhere"}],
                [{"do": "move_to", "target": [4.25, 5.0]}], [{"do": "pick", "slot": "R9-9", "qty": 1}],
                [{"do": "pick", "slot": "R1-1", "sku": "SKU-BLU", "qty": 1}]):
        with pytest.raises(ValueError):
            world.assign_task("bot-1", bad)
    with pytest.raises(ValueError, match="unknown robot"):
        world.assign_task("bot-9", fetch("R1-1", 1))
    with pytest.raises(ValueError, match="unknown order"):
        world.assign_task("bot-1", fetch("R1-1", 1), order="O-404")
    assert all(r.task is None and not r.queue for r in world.robots.values())


def test_pick_fails_when_the_stock_is_gone():
    world = World(WAREHOUSE)
    world.assign_task("bot-1", fetch("R2-4", 2))
    world.assign_task("bot-2", fetch("R2-4", 2))         # valid when assigned, but only one of them gets the stock
    events = run(world, 120, until=lambda ev: "task_failed" in types(ev))
    failed = next(e for e in events if e["type"] == "task_failed")
    assert failed["robot"] == "bot-1" and "holds only 0" in failed["reason"]      # bot-2 was closer
    assert world.slots["R2-4"]["qty"] == 0 and "stock_low" in types(events)


def test_battery_drain_and_empty_battery():
    world = World(WAREHOUSE)
    run(world, 10)
    assert world.robots["bot-1"].battery == pytest.approx(0.9 - 10 * 0.0005)
    world = World(WAREHOUSE)
    world.assign_task("bot-4", [{"do": "move_to", "target": [18.25, 0.75]}])   # 29 cells, 14.5 m
    run(world, 60, until=lambda ev: "task_done" in types(ev))
    assert world.robots["bot-4"].battery == pytest.approx(0.75 - (14.5 / 1.2) * 0.004, abs=0.001)
    assert world.metrics["distance_m"] == 14.5

    world = World(WAREHOUSE, {"start": {"robots": {"bot-4": {"battery": 0.01}}}})
    world.assign_task("bot-4", fetch("R3-1", 1))
    events = run(world, 30)
    assert types(events)[:2] == ["battery_low", "robot_failure"]
    assert events[1]["reason"] == "battery" and events[1]["task"] == "T-1"
    assert world.robots["bot-4"].status == "broken" and world.metrics["min_battery"] == 0
    with pytest.raises(ValueError, match="broken"):
        world.assign_task("bot-4", fetch("R1-1", 1))


def test_charging():
    world = World(WAREHOUSE, {"start": {"robots": {"bot-4": {"battery": 0.15}}}})
    world.send_to_charge("bot-4")                        # all three chargers have a parked robot on them
    events = run(world, 120, until=lambda ev: "task_done" in types(ev))
    bot = world.robots["bot-4"]
    assert bot.cell in world.chargers and bot.battery >= 0.9
    assert "battery_low" not in types(events)            # it was already on its way to charge
    assert world.t == pytest.approx((0.9 - 0.15) / 0.02, abs=8)
    assert sum(r.cell in world.chargers for r in world.robots.values()) == 3


def test_robots_never_share_a_cell():
    world = World(WAREHOUSE)
    jobs = [("bot-1", "R3-1", "pack-1"), ("bot-2", "R1-1", "pack-1"), ("bot-3", "R1-1", "pack-1"),
            ("bot-4", "R3-1", "pack-1")]
    for robot, slot, zone in jobs * 2:                   # same slots, same zone, crossing paths, twice
        world.assign_task(robot, fetch(slot, 2, zone))
    events = run(world, 400, until=lambda ev: types(ev).count("task_done") == 8)
    assert types(events).count("task_done") == 8 and "task_failed" not in types(events)
    assert world.metrics["collisions"] == 0
    assert world.slots["R1-1"]["qty"] == 32 and world.slots["R3-1"]["qty"] == 12


def test_head_on_in_a_corridor():
    world = World(WAREHOUSE)
    world.assign_task("bot-1", [{"do": "move_to", "target": [0.25, 11.75]}])
    run(world, 30, until=lambda ev: "task_done" in types(ev))
    world.assign_task("bot-2", [{"do": "move_to", "target": [0.25, 5.25]}])
    run(world, 30, until=lambda ev: "task_done" in types(ev))
    world.assign_task("bot-1", [{"do": "move_to", "target": [0.25, 3.25]}])     # through bot-2
    world.assign_task("bot-2", [{"do": "move_to", "target": [0.25, 11.25]}])    # through bot-1
    events = run(world, 60, until=lambda ev: types(ev).count("task_done") == 2)
    assert types(events).count("task_done") == 2 and world.metrics["collisions"] == 0


def test_robot_failure_and_blocked_area():
    world = World(WAREHOUSE)
    world.inject(ORDER)
    world.assign_task("bot-2", fetch("R1-1", 3), order="O-1")
    run(world, 4)
    world.inject({"type": "robot_failure", "robot": "bot-2"})
    events = run(world, 1)
    failure = next(e for e in events if e["type"] == "robot_failure")
    assert failure["task"] == "T-1" and failure["order"] == "O-1"
    assert world.robots["bot-2"].status == "broken" and world.orders["O-1"]["status"] == "open"

    world.inject({"type": "block_area", "id": "spill-1", "rect": [8.0, 0.0, 1.5, 2.0]})   # top cross aisle
    world.assign_task("bot-1", fetch("R3-1", 3), order="O-1")
    events = run(world, 200, until=lambda ev: "task_done" in types(ev))
    assert "area_blocked" in types(events) and world.orders["O-1"]["status"] == "done"
    assert world.snapshot()["blocked"] == [{"id": "spill-1", "rect": [8.0, 0.0, 1.5, 2.0]}]
    assert world.metrics["distance_m"] > 40              # had to go around the far end of the racks
    world.inject({"type": "unblock_area", "id": "spill-1"})
    assert world.snapshot()["blocked"] == []


def test_shortage_only_after_delivering_what_exists():
    world = World(WAREHOUSE)
    world.inject({"type": "order", "id": "O-7", "lines": [{"sku": "SKU-PUR", "qty": 6}], "to": "pack-1"})
    with pytest.raises(ValueError, match="deliver what exists first"):
        world.report_shortage("O-7", "only 4 purple totes exist")
    world.assign_task("bot-1", [{"do": "pick", "slot": "R2-4", "qty": 2}, {"do": "pick", "slot": "R4-4", "qty": 2},
                                {"do": "drop"}], order="O-7")           # moves are implied
    run(world, 200, until=lambda ev: "task_done" in types(ev))
    assert world.orders["O-7"]["delivered"] == {"SKU-PUR": 4} and world.orders["O-7"]["status"] == "open"
    world.report_shortage("O-7", "only 4 purple totes exist")
    assert world.orders["O-7"]["status"] == "short" and world.metrics["orders_resolved"] == 1
    assert [s["qty"] for s in world.find_sku("SKU-PUR")] == [0, 0]


def test_find_sku_and_cancel():
    world = World(WAREHOUSE)
    found = world.find_sku("SKU-RED")
    assert [f["slot"] for f in found] == ["R1-1", "R3-1"] and found[0]["qty"] == 40
    assert found[0]["distances"]["bot-4"] == 2.5 and set(found[0]["distances"]) == set(world.robots)
    with pytest.raises(ValueError, match="unknown SKU"):
        world.find_sku("SKU-NOPE")
    world.assign_task("bot-1", fetch("R1-1", 2))
    run(world, 12)
    world.cancel_task("bot-1")
    run(world, 2)
    bot = world.robots["bot-1"]
    assert bot.status == "idle" and bot.task is None and bot.carrying == {"SKU-RED": 2}


def test_scenario_is_deterministic():
    scenario = json.loads((Path(__file__).parent.parent / "data" / "scenarios.json").read_text())["scenarios"][1]

    def play():
        world = World(WAREHOUSE, scenario)
        log = []
        for _ in range(600):
            world.tick()
            for e in world.pop_events():
                log.append(e)
                if e["type"] == "order_created":
                    slot = world.find_sku(e["lines"][0]["sku"])[0]["slot"]
                    robot = min((r for r in world.robots.values() if r.status != "broken"),
                                key=lambda r: len(r.queue) + (r.task is not None))
                    world.assign_task(robot.id, fetch(slot, e["lines"][0]["qty"], e["to"]), order=e["order"])
        return log, world.snapshot()

    first, second = play(), play()
    assert first == second
    assert [e["robot"] for e in first[0] if e["type"] == "robot_failure"] == ["bot-2", "bot-3"]
    assert first[0][0]["type"] == "order_created" and first[0][0]["t"] == 0
