"""Tool schemas + implementations calling the sim (SPEC §4, interface in §11).

Phase 0 stub, created by World. From here on this file belongs to Face & Brain.
"""
from __future__ import annotations

from server.sim import World

TOOL_SCHEMAS: list[dict] = []   # Anthropic tool definitions for SPEC §4


def run_tool(world: World, name: str, args: dict) -> dict:
    """Never raises: errors come back as {"error": "..."}."""
    return {"error": "tools not built yet"}
