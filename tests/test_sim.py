"""Sim tests. Phase 0: the stub World matches the SPEC §8 state shape."""
import json
from pathlib import Path

from server.sim import World

WAREHOUSE = json.loads((Path(__file__).parent.parent / "data" / "warehouse.json").read_text())


def test_snapshot_shape():
    world = World(WAREHOUSE)
    world.tick()
    snap = world.snapshot()
    assert set(snap) == {"t", "speed", "paused", "robots", "slots", "orders", "blocked"}
    assert snap["t"] == 0.1
    assert len(snap["robots"]) == 4
    assert set(snap["robots"][0]) == {"id", "x", "z", "heading", "status", "battery", "carrying"}
    assert snap["slots"]["R1-1"] == 40
    assert world.pop_events() == []
