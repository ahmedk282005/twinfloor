"""Claude call + tool loop (SPEC §4/§5, interface in §11).

Phase 0 stub, created by World. From here on this file belongs to Face & Brain.
"""
from __future__ import annotations

from typing import Awaitable, Callable

from server.sim import World


async def handle_trigger(world: World, trigger: dict,
                         emit: Callable[[dict], Awaitable[None]]) -> None:
    """trigger: {"kind": "command", "text": ...} or {"kind": "events", "events": [...]}.
    emit sends a message to the browser, e.g. {"type": "log", ...}."""
    await emit({"type": "log", "source": "agent", "text": "agent not built yet"})


async def review_run(result: dict, event_log: list[dict], playbook: str) -> str:
    """Practice mode: returns the new playbook text (SPEC §7)."""
    return playbook
