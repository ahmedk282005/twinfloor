"""Pathfinding and validator tests."""
import copy
import json
from pathlib import Path

from server.pathfinding import Grid
from server.validate import validate_warehouse

WAREHOUSE = json.loads((Path(__file__).parent.parent / "data" / "warehouse.json").read_text())


def test_cells_and_rects():
    grid = Grid(WAREHOUSE)
    assert (grid.cols, grid.rows) == (40, 24)
    assert grid.cell_of([3.75, 3.25]) == (7, 6)
    assert grid.center((7, 6)) == (3.75, 3.25)
    # R1 is [4, 2, 0.8, 8]: columns 8 and 9, rows 4..19
    assert (8, 4) in grid.static and (9, 19) in grid.static
    assert (7, 6) not in grid.static and (10, 6) not in grid.static and (8, 3) not in grid.static


def test_path_goes_around_a_rack():
    grid = Grid(WAREHOUSE)
    start, goal = (7, 12), (10, 12)             # left and right of R1, at mid height
    path = grid.astar(start, goal)
    assert path[0] == start and path[-1] == goal
    assert not set(path) & grid.static
    assert all(abs(a[0] - b[0]) + abs(a[1] - b[1]) == 1 for a, b in zip(path, path[1:]))
    assert len(path) - 1 == 3 + 2 * 8           # the shortest detour goes around the rack's end


def test_blocked_and_area_cells():
    grid = Grid(WAREHOUSE)
    assert grid.astar((0, 0), (8, 4)) is None                    # goal inside a rack
    wall = {(i, j) for i in (20, 21) for j in range(grid.rows)}
    assert grid.astar((0, 0), (30, 0), blocked=wall) is None     # hard wall
    assert grid.astar((0, 0), (30, 0), area=wall) is None        # can't enter an area
    assert grid.astar((20, 1), (30, 1), area=wall) is not None   # but can drive out of one


def test_sample_warehouse_is_valid():
    assert validate_warehouse(WAREHOUSE) == []


def test_validator_finds_problems():
    wh = copy.deepcopy(WAREHOUSE)
    wh["racks"][0]["slots"][0]["sku"] = "SKU-NOPE"
    wh["racks"][0]["slots"][1]["access"] = [4.25, 5.25]          # inside the rack
    wh["racks"][0]["slots"][2]["access"] = [1.25, 7.25]          # not next to the rack
    wh["zones"][2]["points"] = [[25.0, 6.75]]                    # outside the floor
    wh["obstacles"].append({"id": "wall", "rect": [15.5, 0, 0.5, 12]})   # cuts off the packing zones
    problems = "\n".join(validate_warehouse(wh))
    for expected in ("unknown SKU", "blocked cell", "not next to rack", "outside the floor", "not reachable"):
        assert expected in problems
    assert validate_warehouse({"name": "broken"})[0].startswith("malformed")
