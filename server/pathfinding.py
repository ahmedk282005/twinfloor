"""Grid building + A* pathfinding (SPEC §1, §3)."""
from __future__ import annotations

import heapq
import math

Cell = tuple[int, int]
EPS = 1e-9
NEIGHBOURS = ((1, 0), (-1, 0), (0, 1), (0, -1))


class Grid:
    """Navigation grid of a warehouse file. `static` holds the cells of racks and obstacles."""

    def __init__(self, warehouse: dict):
        self.cell: float = warehouse["cell"]
        self.cols = round(warehouse["size"]["width"] / self.cell)
        self.rows = round(warehouse["size"]["length"] / self.cell)
        self.static: set[Cell] = set()
        for item in warehouse.get("racks", []) + warehouse.get("obstacles", []):
            self.static |= self.rect_cells(item["rect"])

    def cell_of(self, point) -> Cell:
        return (math.floor(point[0] / self.cell + EPS), math.floor(point[1] / self.cell + EPS))

    def center(self, c: Cell) -> tuple[float, float]:
        return ((c[0] + 0.5) * self.cell, (c[1] + 0.5) * self.cell)

    def in_bounds(self, c: Cell) -> bool:
        return 0 <= c[0] < self.cols and 0 <= c[1] < self.rows

    def free(self, c: Cell) -> bool:
        return self.in_bounds(c) and c not in self.static

    def rect_cells(self, rect) -> set[Cell]:
        """All in-bounds cells that a rect [x, z, w, d] overlaps."""
        x, z, w, d = rect
        i0, i1 = math.floor(x / self.cell + EPS), math.ceil((x + w) / self.cell - EPS) - 1
        j0, j1 = math.floor(z / self.cell + EPS), math.ceil((z + d) / self.cell - EPS) - 1
        return {(i, j) for i in range(max(i0, 0), min(i1, self.cols - 1) + 1)
                for j in range(max(j0, 0), min(j1, self.rows - 1) + 1)}

    def astar(self, start: Cell, goal: Cell, blocked=frozenset(), area=frozenset()) -> list[Cell] | None:
        """Shortest 4-neighbour path from start to goal (both included), or None.

        `blocked` cells can't be entered. `area` cells (blocked areas from events) can't be
        entered from outside, but a robot already inside may drive out through them.
        """
        if start == goal:
            return [start]
        if not self.free(goal) or goal in blocked:
            return None
        g = {start: 0}
        came: dict[Cell, Cell] = {}
        heap = [(abs(start[0] - goal[0]) + abs(start[1] - goal[1]), 0, start)]
        while heap:
            _, neg_g, cur = heapq.heappop(heap)
            if cur == goal:
                path = [cur]
                while cur in came:
                    cur = came[cur]
                    path.append(cur)
                return path[::-1]
            if -neg_g > g[cur]:
                continue
            for di, dj in NEIGHBOURS:
                n = (cur[0] + di, cur[1] + dj)
                if not self.free(n) or n in blocked or (n in area and cur not in area):
                    continue
                ng = g[cur] + 1
                if ng < g.get(n, math.inf):
                    g[n] = ng
                    came[n] = cur
                    heapq.heappush(heap, (ng + abs(n[0] - goal[0]) + abs(n[1] - goal[1]), -ng, n))
        return None
