"""Practice loop + playbook update (SPEC §7, §11).

One scenario runs N times at high speed. The World pauses while Claude thinks, so the score
doesn't depend on network speed (live runs do the same, see Hub.run_agent in main.py). After each run Claude reviews it (agent.review_run) and the
returned text becomes the new data/playbook.md. What improves is the fleet manager's written
strategy, not the robots' driving; scores are reported as they are.
"""
from __future__ import annotations

import asyncio
import difflib
import logging
from pathlib import Path

from server import agent, scenarios
from server.sim import World

log = logging.getLogger("twinfloor")
PLAYBOOK = Path(__file__).resolve().parent.parent / "data" / "playbook.md"
PRACTICE_SPEED = 20.0
MAX_RUNS = 10
EVENT_LOG_LIMIT = 120          # events passed to the review, newest kept
BROADCASTS_PER_SECOND = 10


def compact_event_log(world: World) -> list[dict]:
    """The run's events for the review: no robot_idle noise, capped in length."""
    events = [e for e in world.event_log if e["type"] != "robot_idle"]
    return events[-EVENT_LOG_LIMIT:]


def playbook_diff(old: str, new: str) -> str:
    lines = difflib.unified_diff(old.splitlines(), new.splitlines(), "playbook before", "playbook after",
                                 lineterm="", n=1)
    return "\n".join(lines)


async def run_once(hub, scenario: dict, needs_decision) -> World:
    """One practice run on hub.world. Claude is called on the SPEC §5 triggers, with the sim paused."""
    world = World(hub.warehouse, scenario)
    world.speed = PRACTICE_SPEED
    hub.world = world
    pending: list[dict] = []
    carry = 0.0
    while not scenarios.finished(world, scenario):
        if hub.held(world):                               # the operator pressed pause
            await asyncio.sleep(1 / BROADCASTS_PER_SECOND)
            continue
        carry += world.speed * 10 / BROADCASTS_PER_SECOND
        n, carry = int(carry), carry - int(carry)
        for _ in range(n):
            world.tick()
            events = world.pop_events()
            for event in events:
                await hub.log("sim", hub.describe(event), event=event)
            pending.extend(events)
            if any(needs_decision(world, e) for e in pending):
                trigger, pending = {"kind": "events", "events": pending}, []
                await hub.run_agent(trigger, world)       # no ticks meanwhile: the clock stands still
            if world.paused:                              # the operator pressed pause during the batch
                break
            if scenarios.finished(world, scenario):
                break
        await asyncio.sleep(1 / BROADCASTS_PER_SECOND)    # the sim loop broadcasts the state meanwhile
    return world


async def run_practice(hub, scenario: dict, runs: int, needs_decision) -> list[dict]:
    """Run the scenario `runs` times; after each run update the playbook and send "run_result"."""
    runs = max(1, min(int(runs), MAX_RUNS))
    results = []
    await hub.log("sim", f"practice started: {scenario['title']}, {runs} runs at {PRACTICE_SPEED:.0f}×. "
                  "The fleet manager's written rules are practised, not the robots' driving.")
    for run in range(1, runs + 1):
        world = await run_once(hub, scenario, needs_decision)
        result = scenarios.run_result(world, scenario, run=run, mode="practice")
        old = PLAYBOOK.read_text() if PLAYBOOK.exists() else ""
        new = old
        await hub.emit({"type": "agent_status", "thinking": True})
        try:
            reviewed = await agent.review_run(result, compact_event_log(world), old)
            if isinstance(reviewed, str) and reviewed.strip():
                new = reviewed if reviewed.endswith("\n") else reviewed + "\n"
        except Exception as exc:                          # keep the old playbook, show the error
            log.exception("review_run failed")
            await hub.log("agent", f"playbook review failed: {exc}")
        finally:
            await hub.emit({"type": "agent_status", "thinking": False})
        if new != old:
            PLAYBOOK.write_text(new)
        result["playbook_diff"] = playbook_diff(old, new)
        result["playbook"] = new
        results.append(result)
        await hub.emit(result)
        await hub.log("sim", f"practice run {run}/{runs}: score {result['score']}, "
                      + ("passed" if result["passed"] else "not passed")
                      + (", playbook updated" if new != old else ", playbook unchanged"))
    scores = ", ".join(str(r["score"]) for r in results)
    await hub.log("sim", f"practice finished: scores per run {scores}")
    return results
