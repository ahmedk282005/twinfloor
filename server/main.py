"""FastAPI app: serves web/, WebSocket /ws, runs the sim loop (SPEC §8, §11)."""
from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles

load_dotenv()

from server import agent, practice, scenarios  # noqa: E402  (after load_dotenv so the key is in the env)
from server.sim import World  # noqa: E402
from server.validate import validate_warehouse  # noqa: E402

log = logging.getLogger("twinfloor")
ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
STATE_HZ = 10                      # "state" broadcasts per real second
# Events that need a decision from the agent (SPEC §5).
DECISION_EVENTS = {"order_created", "task_failed", "robot_failure", "area_blocked",
                   "robot_idle", "battery_low"}


def load_warehouse() -> dict:
    warehouse = json.loads((DATA / "warehouse.json").read_text())
    problems = validate_warehouse(warehouse)
    if problems:
        raise RuntimeError("data/warehouse.json is not valid:\n  " + "\n  ".join(problems))
    return warehouse


def describe(event: dict) -> str:
    """One line for the UI log: 'robot_failure: robot=bot-2, reason=failure'."""
    details = ", ".join(f"{k}={v}" for k, v in event.items() if k not in ("type", "t") and v not in (None, [], {}))
    return f"{event['type']}: {details}" if details else event["type"]


class Hub:
    """Everything the server holds in memory."""

    def __init__(self) -> None:
        self.warehouse = load_warehouse()
        self.world = World(self.warehouse)
        self.clients: set[WebSocket] = set()
        self.agent_lock = asyncio.Lock()      # one Claude call at a time
        self.pending_events: list[dict] = []  # sim events waiting for the agent
        self.tasks: set[asyncio.Task] = set()
        self.scenario: dict | None = None     # the scenario being run, None when free play
        self.strategy = "agent"               # "agent" (Claude) or "greedy" (built-in, no AI)
        self.run_counts: dict[str, int] = {}  # scenario id -> runs so far
        self.practice: asyncio.Task | None = None   # the running practice loop, if any
        self.describe = describe
        self.user_speed = 1.0                 # the speed the operator chose (practice runs use their own)
        self.thinking_world: World | None = None   # the World that stands still while Claude thinks

    async def emit(self, msg: dict) -> None:
        """Send one message to every connected browser."""
        text = json.dumps(msg)
        for ws in list(self.clients):
            try:
                await ws.send_text(text)
            except Exception:
                self.clients.discard(ws)

    async def log(self, source: str, text: str, **extra) -> None:
        await self.emit({"type": "log", "source": source, "text": text, **extra})

    def spawn(self, coro) -> None:
        task = asyncio.create_task(coro)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def run_agent(self, trigger: dict, world: World) -> None:
        """One Claude call on `world`, the World the trigger came from (bound by the caller)."""
        async with self.agent_lock:
            if world is not self.world:       # a reset or a new run happened while this call waited
                if trigger.get("kind") != "command":
                    return                    # old events mean nothing in the new World
                world = self.world            # an operator command applies to what is on screen
            world.metrics["agent_calls"] += 1
            self.thinking_world = world       # the clock of this World stands still while Claude thinks
            try:
                await agent.handle_trigger(world, trigger, self.emit)
            except Exception as exc:  # errors must be visible in the UI
                log.exception("agent failed")
                await self.log("agent", f"agent error: {exc}")
                await self.emit({"type": "agent_status", "thinking": False})
            finally:
                self.thinking_world = None

    def held(self, world: World) -> bool:
        """True while the sim must not tick: the operator paused it, or Claude is thinking about it."""
        return world.paused or self.thinking_world is world

    def state_message(self) -> dict:
        """The "state" message (SPEC §8). `paused` is true for either kind of pause; `paused_by` says which."""
        world = self.world
        paused_by = "operator" if world.paused else "agent" if self.thinking_world is world else None
        return {"type": "state", **world.snapshot(), "paused": paused_by is not None, "paused_by": paused_by}

    def reset(self, scenario: dict | None = None, strategy: str = "agent") -> None:
        """New World from the warehouse file (plus a scenario). Keeps the speed."""
        self.stop_practice()
        self.world = World(self.warehouse, scenario)
        self.world.speed = self.user_speed
        self.scenario, self.strategy = scenario, strategy
        self.pending_events.clear()

    async def start_scenario(self, msg: dict) -> None:
        scenario = scenarios.load_scenarios().get(msg.get("id"))
        mode = msg.get("mode", "live")
        if scenario is None:
            await self.log("sim", f"unknown scenario {msg.get('id')!r}; known: "
                           + ", ".join(scenarios.load_scenarios()))
        elif mode == "practice":
            self.reset()
            self.practice = asyncio.create_task(self.run_practice(scenario, msg.get("runs", 3)))
        else:
            strategy = "greedy" if msg.get("strategy") == "greedy" else "agent"
            self.reset(scenario, strategy)
            self.world.paused = False
            who = "built-in greedy strategy, no AI" if strategy == "greedy" else "agent"
            await self.log("sim", f"scenario started: {scenario['title']} ({who})", scenario=scenario["id"])

    async def run_practice(self, scenario: dict, runs) -> None:
        try:
            await practice.run_practice(self, scenario, runs, needs_decision)
        except asyncio.CancelledError:        # a reset or a new run took over; leave its World alone
            await self.log("sim", "practice stopped")
            raise
        except Exception as exc:
            log.exception("practice failed")
            await self.log("sim", f"practice failed: {exc}")
        self.practice = None
        self.world.speed = self.user_speed    # back to the speed the operator had chosen
        self.world.paused = True              # leave the last run on screen, frozen

    def stop_practice(self) -> None:
        if self.practice and not self.practice.done() and self.practice is not asyncio.current_task():
            self.practice.cancel()
        self.practice = None

    async def finish_scenario(self) -> None:
        scenario, self.scenario = self.scenario, None
        run = self.run_counts[scenario["id"]] = self.run_counts.get(scenario["id"], 0) + 1
        result = scenarios.run_result(self.world, scenario, run=run, strategy=self.strategy)
        await self.emit(result)
        await self.log("sim", f"scenario finished: {scenario['title']}, score {result['score']}, "
                       + ("passed" if result["passed"] else "not passed"))


hub: Hub


async def sim_loop() -> None:
    carry = 0.0   # fractional ticks left over (keeps odd speeds exact)
    while True:
        await asyncio.sleep(1 / STATE_HZ)
        try:
            world = hub.world
            events: list[dict] = []
            if hub.practice:                  # the practice loop drives the World; only show it
                await hub.emit(hub.state_message())
                continue
            if not hub.held(world):
                carry += world.speed * 10 / STATE_HZ
                n, carry = int(carry), carry - int(carry)
                for _ in range(n):
                    world.tick()
                    if hub.scenario and hub.strategy == "greedy":
                        # per tick, exactly like the headless runner: same score at every speed
                        new = world.pop_events()
                        events.extend(new)
                        if new or world.ticks % 10 == 0:
                            scenarios.greedy_step(world, new)
                    if hub.scenario and scenarios.finished(world, hub.scenario):
                        break                 # stop exactly at the end of the run
            await hub.emit(hub.state_message())

            events.extend(world.pop_events())
            for event in events:
                await hub.log("sim", describe(event), event=event)
            if hub.scenario and scenarios.finished(world, hub.scenario):
                await hub.finish_scenario()
            if hub.strategy == "greedy":      # no Claude calls in this mode
                continue
            hub.pending_events.extend(events)
            if (not hub.agent_lock.locked()
                    and any(needs_decision(world, e) for e in hub.pending_events)):
                events, hub.pending_events = hub.pending_events, []
                hub.spawn(hub.run_agent({"kind": "events", "events": events}, world))
        except Exception:
            log.exception("sim loop error")


def needs_decision(world: World, event: dict) -> bool:
    if event.get("type") == "robot_idle":    # only worth a Claude call if there is work left
        return any(o["status"] in ("open", "in_progress") for o in world.orders.values())
    return event.get("type") in DECISION_EVENTS


@asynccontextmanager
async def lifespan(app: FastAPI):
    global hub
    hub = Hub()
    loop = asyncio.create_task(sim_loop())
    yield
    loop.cancel()


app = FastAPI(title="TwinFloor", lifespan=lifespan)


async def handle_message(msg: dict) -> None:
    kind = msg.get("type")
    world = hub.world
    if kind == "command":
        text = str(msg.get("text", "")).strip()
        if text:
            await hub.log("operator", text)
            hub.spawn(hub.run_agent({"kind": "command", "text": text}, world))
    elif kind == "control":
        action = msg.get("action")
        if action == "pause":
            world.paused = True
        elif action == "resume":
            world.paused = False
        elif action == "speed":
            world.speed = min(max(float(msg.get("value", 1)), 0.1), 50.0)
            if not hub.practice:
                hub.user_speed = world.speed
        elif action == "reset":
            hub.reset()
        await hub.log("sim", f"control: {action}"
                      + (f" {msg.get('value')}" if action == "speed" else ""))
    elif kind == "inject":
        try:
            world.inject(msg.get("event") or {})
        except ValueError as exc:
            await hub.log("sim", f"inject failed: {exc}")
    elif kind == "load_warehouse":
        scene = msg.get("scene")
        problems = validate_warehouse(scene) if isinstance(scene, dict) else ["scene must be an object"]
        if problems:
            await hub.log("sim", "warehouse rejected: " + "; ".join(problems[:5]), problems=problems)
        else:
            hub.warehouse = scene
            hub.reset()
            await hub.emit({"type": "scene", "scene": scene})
            await hub.log("sim", f"loaded warehouse: {scene.get('name', 'unnamed')}")
    elif kind == "run_scenario":
        await hub.start_scenario(msg)
    else:
        await hub.log("sim", f"unknown message type: {kind!r}")


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket) -> None:
    await ws.accept()
    await ws.send_text(json.dumps({"type": "scene", "scene": hub.warehouse}))
    hub.clients.add(ws)
    try:
        while True:
            raw = await ws.receive_text()
            try:
                msg = json.loads(raw)
                if not isinstance(msg, dict):
                    raise ValueError("message must be a JSON object")
                await handle_message(msg)
            except Exception as exc:
                log.exception("bad message")
                await hub.log("sim", f"error handling message: {exc}")
    except WebSocketDisconnect:
        pass
    finally:
        hub.clients.discard(ws)


# Last, so /ws and API routes win over the static files.
app.mount("/", StaticFiles(directory=ROOT / "web", html=True), name="web")
