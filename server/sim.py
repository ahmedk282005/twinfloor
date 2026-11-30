"""World state, tick(), tasks, orders, events (SPEC §3, interface in §11).

Phase 0: stub. Robots from the warehouse file stand still.
"""
from __future__ import annotations

import copy


class World:
    def __init__(self, warehouse: dict, scenario: dict | None = None):
        self.warehouse = copy.deepcopy(warehouse)
        self.scenario = scenario
        self.t: float = 0.0          # simulated seconds
        self.speed: float = 1.0      # 1, 2, 5, 20
        self.paused: bool = False
        self.metrics: dict = {}      # live metrics, keys as in SPEC §7
        self._events: list[dict] = []

    def tick(self) -> None:
        """Advance 0.1 simulated seconds."""
        self.t = round(self.t + 0.1, 1)

    def snapshot(self) -> dict:
        """Payload of the "state" message (SPEC §8), without "type"."""
        return {
            "t": self.t,
            "speed": self.speed,
            "paused": self.paused,
            "robots": [
                {"id": r["id"], "x": r["at"][0], "z": r["at"][1],
                 "heading": 0.0,          # radians, 0 = +x, pi/2 = +z
                 "status": "idle", "battery": r["battery"],
                 "carrying": {}}          # {sku_id: qty}
                for r in self.warehouse["robots"]
            ],
            "slots": {s["id"]: s["qty"]
                      for rack in self.warehouse["racks"] for s in rack["slots"]},
            "orders": [],
            "blocked": [],               # [{"id", "rect": [x, z, w, d]}]
        }

    def summary(self) -> dict:
        """Compact state for the agent's get_state tool."""
        raise NotImplementedError("sim not built yet")

    def find_sku(self, sku: str) -> list[dict]:
        """[{"slot", "qty", "distances": {robot_id: metres}}]"""
        raise NotImplementedError("sim not built yet")

    def assign_task(self, robot: str, steps: list[dict], order: str | None = None) -> str:
        """Returns the task id; raises ValueError("clear reason") if invalid."""
        raise NotImplementedError("sim not built yet")

    def cancel_task(self, robot: str) -> None:
        raise NotImplementedError("sim not built yet")

    def send_to_charge(self, robot: str) -> str:
        """Returns the task id."""
        raise NotImplementedError("sim not built yet")

    def report_shortage(self, order: str, note: str) -> None:
        raise NotImplementedError("sim not built yet")

    def inject(self, event: dict) -> None:
        """Any scenario event (SPEC §6), e.g. from a UI button."""
        raise NotImplementedError("sim not built yet")

    def pop_events(self) -> list[dict]:
        """Sim events since the last call, each {"type", "t", ...}."""
        events, self._events = self._events, []
        return events
