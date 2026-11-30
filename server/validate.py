"""Warehouse validator (SPEC §2). Every warehouse file is checked before use."""
from __future__ import annotations

from collections import deque

from server.pathfinding import NEIGHBOURS, Grid


def validate_warehouse(warehouse: dict) -> list[str]:
    """Return a list of problems; an empty list means the file is valid."""
    try:
        return _check(warehouse)
    except Exception as exc:  # malformed file: missing keys, wrong types
        return [f"malformed warehouse file: {type(exc).__name__}: {exc}"]


def _check(wh: dict) -> list[str]:
    problems: list[str] = []
    cell, size = wh["cell"], wh["size"]
    width, length = size["width"], size["length"]
    if cell <= 0 or width <= 0 or length <= 0:
        return ["cell and size must be positive"]
    if not wh.get("robots"):
        problems.append("no robots")
    grid = Grid(wh)

    def inside(p) -> bool:
        return 0 <= p[0] < width and 0 <= p[1] < length

    def rect_ok(kind: str, item: dict) -> None:
        x, z, w, d = item["rect"]
        if w <= 0 or d <= 0 or x < 0 or z < 0 or x + w > width + 1e-9 or z + d > length + 1e-9:
            problems.append(f"{kind} {item['id']}: rect {item['rect']} is not inside the floor")

    ids: set[str] = set()

    def unique(kind: str, item_id: str) -> None:
        if item_id in ids:
            problems.append(f"{kind} id {item_id!r} is used twice")
        ids.add(item_id)

    skus = {s["id"] for s in wh.get("skus", [])}
    points: list[tuple[str, tuple]] = []      # (label, cell) that robots must reach

    for rack in wh.get("racks", []):
        unique("rack", rack["id"])
        rect_ok("rack", rack)
        rack_cells = grid.rect_cells(rack["rect"])
        for slot in rack["slots"]:
            unique("slot", slot["id"])
            label = f"slot {slot['id']}"
            if slot["sku"] not in skus:
                problems.append(f"{label}: unknown SKU {slot['sku']!r}")
            if slot["qty"] < 0:
                problems.append(f"{label}: negative qty")
            if not inside(slot["access"]):
                problems.append(f"{label}: access point {slot['access']} is outside the floor")
                continue
            c = grid.cell_of(slot["access"])
            if not grid.free(c):
                problems.append(f"{label}: access point {slot['access']} is in a blocked cell")
            elif not any((c[0] + di, c[1] + dj) in rack_cells for di, dj in NEIGHBOURS):
                problems.append(f"{label}: access point {slot['access']} is not next to rack {rack['id']}")
            points.append((label, c))

    for zone in wh.get("zones", []):
        unique("zone", zone["id"])
        rect_ok("zone", zone)
        if zone["type"] not in ("charging", "dock", "packing"):
            problems.append(f"zone {zone['id']}: unknown type {zone['type']!r}")
        if not zone.get("points"):
            problems.append(f"zone {zone['id']}: no points")
        for p in zone.get("points", []):
            label = f"zone {zone['id']} point {p}"
            if not inside(p):
                problems.append(f"{label}: outside the floor")
                continue
            c = grid.cell_of(p)
            if not grid.free(c):
                problems.append(f"{label}: in a blocked cell")
            points.append((label, c))

    for obstacle in wh.get("obstacles", []):
        unique("obstacle", obstacle["id"])
        rect_ok("obstacle", obstacle)

    robot_cells: dict[tuple, str] = {}
    for robot in wh.get("robots", []):
        unique("robot", robot["id"])
        label = f"robot {robot['id']}"
        if not 0 <= robot["battery"] <= 1:
            problems.append(f"{label}: battery must be 0.0 … 1.0")
        if robot["capacity"] < 1:
            problems.append(f"{label}: capacity must be at least 1")
        if not inside(robot["at"]):
            problems.append(f"{label}: start {robot['at']} is outside the floor")
            continue
        c = grid.cell_of(robot["at"])
        if not grid.free(c):
            problems.append(f"{label}: starts in a blocked cell")
            continue
        if c in robot_cells:
            problems.append(f"{label}: starts in the same cell as {robot_cells[c]}")
        robot_cells[c] = robot["id"]

    # Reachability: flood fill from each robot, every access/zone point must be reached.
    for start, robot_id in robot_cells.items():
        seen, queue = {start}, deque([start])
        while queue:
            cur = queue.popleft()
            for di, dj in NEIGHBOURS:
                n = (cur[0] + di, cur[1] + dj)
                if n not in seen and grid.free(n):
                    seen.add(n)
                    queue.append(n)
        for label, c in points:
            if grid.free(c) and c not in seen:
                problems.append(f"{label}: not reachable from robot {robot_id}")
    return problems
