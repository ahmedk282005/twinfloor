"""Tool schemas + implementations calling the sim (SPEC §4, interface in §11)."""
from __future__ import annotations

from server.sim import World

_STEP = {
    "type": "object",
    "properties": {
        "do": {"type": "string", "enum": ["move_to", "pick", "drop"]},
        "target": {"description": "move_to only: a slot id (drives to its access point), a zone id, "
                                  "or [x, z] in metres.",
                   "anyOf": [{"type": "string"},
                             {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2}]},
        "slot": {"type": "string", "description": "pick only: slot id, e.g. R1-1."},
        "sku": {"type": "string", "description": "pick only, optional: SKU id, e.g. SKU-RED."},
        "qty": {"type": "integer", "minimum": 1, "description": "pick only: number of items."},
    },
    "required": ["do"],
}


def _tool(name: str, description: str, properties: dict | None = None, required: list[str] | None = None) -> dict:
    return {"name": name, "description": description,
            "input_schema": {"type": "object", "properties": properties or {}, "required": required or []}}


TOOL_SCHEMAS: list[dict] = [
    _tool("get_state",
          "Fresh compact snapshot: time, robots (status, position, battery, carrying, task), unresolved "
          "orders, blocked areas, chargers, slots with stock. You already get one with every trigger; "
          "call this only if you need to re-check after acting."),
    _tool("find_sku",
          "Slots that hold a SKU, with the quantity in stock and the driving distance in metres from "
          "each robot. Use it to pick the closest robot or to answer 'which robot is closest to …'.",
          {"sku": {"type": "string", "description": "SKU id, e.g. SKU-RED."}}, ["sku"]),
    _tool("assign_task",
          "Give one robot a complete task: an ordered list of steps. Typical: move_to slot, pick, "
          "move_to packing zone, drop. Several picks before one drop are fine while the total stays "
          "within the robot's capacity. The task queues behind the robot's current task. Returns the "
          "task id, or an error that says what to fix.",
          {"robot": {"type": "string"},
           "order": {"type": "string", "description": "Order id this task works on, if any."},
           "steps": {"type": "array", "items": _STEP, "minItems": 1}},
          ["robot", "steps"]),
    _tool("cancel_task", "Stop a robot's current task. Anything it carries stays on the robot.",
          {"robot": {"type": "string"}}, ["robot"]),
    _tool("send_to_charge", "Send a robot to a free charger; it charges up to 90%.",
          {"robot": {"type": "string"}}, ["robot"]),
    _tool("report_shortage",
          "Mark an order as short because stock is not enough, after everything that exists has been "
          "delivered. The note tells the operator why.",
          {"order": {"type": "string"}, "note": {"type": "string"}}, ["order", "note"]),
    _tool("say", "Show one short message to the operator in the UI log. Call it once at the end with a "
                 "one-sentence summary, or with the answer if the operator asked a question.",
          {"text": {"type": "string"}}, ["text"]),
]


def run_tool(world: World, name: str, args: dict) -> dict:
    """Never raises: errors come back as {"error": "..."}."""
    try:
        world.metrics["tool_calls"] = world.metrics.get("tool_calls", 0) + 1   # SPEC §7 metric
    except Exception:
        pass
    try:
        if not isinstance(args, dict):
            return {"error": "tool input must be a JSON object"}
        if name == "get_state":
            return world.summary()
        if name == "find_sku":
            return {"slots": world.find_sku(args["sku"])}
        if name == "assign_task":
            return {"task_id": world.assign_task(args["robot"], args["steps"], args.get("order"))}
        if name == "cancel_task":
            world.cancel_task(args["robot"])
            return {"ok": True}
        if name == "send_to_charge":
            return {"task_id": world.send_to_charge(args["robot"])}
        if name == "report_shortage":
            world.report_shortage(args["order"], args["note"])
            return {"ok": True}
        if name == "say":
            return {"ok": True} if str(args["text"]).strip() else {"error": "text must not be empty"}
        return {"error": f"unknown tool {name!r}; valid tools: {[t['name'] for t in TOOL_SCHEMAS]}"}
    except KeyError as exc:
        return {"error": f"missing argument {exc.args[0]!r} for {name}"}
    except ValueError as exc:
        return {"error": str(exc)}
    except Exception as exc:   # anything else (e.g. NotImplementedError) must still reach Claude and the UI
        return {"error": f"{type(exc).__name__}: {exc}"}
