"""Face & Brain: tools + agent loop against a tiny fake World and a scripted fake Claude (no API calls)."""
import asyncio
from types import SimpleNamespace

from server import agent
from server.tools import TOOL_SCHEMAS, run_tool


class FakeWorld:
    """Just enough of the SPEC §11 interface."""

    def __init__(self):
        self.metrics = {"tool_calls": 0}
        self.tasks, self.said, self.short = [], [], []

    def summary(self):
        return {"t": 0.0, "robots": [{"id": "bot-1", "status": "idle", "battery": 0.9}], "orders": []}

    def find_sku(self, sku):
        if sku != "SKU-RED":
            raise ValueError(f"unknown sku {sku!r}; valid: ['SKU-RED']")
        return [{"slot": "R1-1", "qty": 40, "distances": {"bot-1": 5.5}}]

    def assign_task(self, robot, steps, order=None):
        if robot != "bot-1":
            raise ValueError(f"unknown robot {robot!r}; valid: ['bot-1']")
        self.tasks.append((robot, steps, order))
        return f"T-{len(self.tasks)}"

    def cancel_task(self, robot): ...
    def send_to_charge(self, robot): return "T-99"
    def report_shortage(self, order, note): self.short.append((order, note))


STEPS = [{"do": "move_to", "target": "R1-1"}, {"do": "pick", "slot": "R1-1", "qty": 3},
         {"do": "move_to", "target": "pack-1"}, {"do": "drop"}]


def test_schemas_cover_spec_tools():
    assert [t["name"] for t in TOOL_SCHEMAS] == [
        "get_state", "find_sku", "assign_task", "cancel_task", "send_to_charge", "report_shortage", "say"]
    assert all(t["input_schema"]["type"] == "object" and t["description"] for t in TOOL_SCHEMAS)


def test_run_tool_results_and_errors():
    w = FakeWorld()
    assert run_tool(w, "get_state", {})["robots"][0]["id"] == "bot-1"
    assert run_tool(w, "find_sku", {"sku": "SKU-RED"})["slots"][0]["slot"] == "R1-1"
    assert run_tool(w, "assign_task", {"robot": "bot-1", "steps": STEPS}) == {"task_id": "T-1"}
    assert run_tool(w, "send_to_charge", {"robot": "bot-1"}) == {"task_id": "T-99"}
    assert run_tool(w, "report_shortage", {"order": "O-1", "note": "none left"}) == {"ok": True}
    # never raises: ValueError text, missing args, unknown tools all come back as {"error": ...}
    assert "unknown robot" in run_tool(w, "assign_task", {"robot": "bot-9", "steps": STEPS})["error"]
    assert "missing argument 'steps'" in run_tool(w, "assign_task", {"robot": "bot-1"})["error"]
    assert "unknown tool" in run_tool(w, "fly", {})["error"]
    assert w.metrics["tool_calls"] == 8


def _use(i, name, **inp):
    return SimpleNamespace(type="tool_use", id=f"tu{i}", name=name, input=inp)


def _resp(*blocks, stop="tool_use"):
    return SimpleNamespace(content=list(blocks), stop_reason=stop,
                           usage=SimpleNamespace(input_tokens=1, output_tokens=1))


class FakeClaude:
    def __init__(self, script):
        self.script, self.requests = list(script), []
        self.messages = SimpleNamespace(create=self.create)

    async def create(self, **kwargs):
        self.requests.append({**kwargs, "messages": list(kwargs["messages"])})
        return self.script.pop(0)


def _run(script, trigger, monkeypatch):
    world, fake, out = FakeWorld(), FakeClaude(script), []
    monkeypatch.setattr(agent, "_client", fake)

    async def emit(msg):
        out.append(msg)

    asyncio.run(agent.handle_trigger(world, trigger, emit))
    return world, fake, out


def test_loop_runs_tools_and_reports(monkeypatch):
    script = [
        _resp(SimpleNamespace(type="text", text="Closest is bot-1."),
              _use(1, "assign_task", robot="bot-9", steps=STEPS)),            # wrong id -> error result
        _resp(_use(2, "assign_task", robot="bot-1", steps=STEPS), _use(3, "say", text="bot-1 is on it.")),
        _resp(SimpleNamespace(type="text", text="Done."), stop="end_turn"),
    ]
    world, fake, out = _run(script, {"kind": "command", "text": "bring three red boxes to packing 1"}, monkeypatch)

    assert [t[0] for t in world.tasks] == ["bot-1"]
    assert out[0] == {"type": "agent_status", "thinking": True}
    assert out[-1] == {"type": "agent_status", "thinking": False}
    logs = [m for m in out if m["type"] == "log"]
    assert any(m.get("error") and "unknown robot" in m["text"] for m in logs)
    assert any(m.get("kind") == "say" and m["text"] == "bot-1 is on it." for m in logs)
    # first request carries state + trigger; the error went back to Claude as an is_error tool_result
    first = fake.requests[0]["messages"][0]["content"]
    assert "Current state:" in first and "bring three red boxes" in first
    back = fake.requests[1]["messages"][-1]["content"][0]
    assert back["type"] == "tool_result" and back["tool_use_id"] == "tu1" and back["is_error"]
    assert "Playbook:" in fake.requests[0]["system"]


def test_loop_stops_after_eight_tool_calls(monkeypatch):
    script = [_resp(*[_use(i, "find_sku", sku="SKU-RED") for i in range(5)]),
              _resp(*[_use(10 + i, "find_sku", sku="SKU-RED") for i in range(5)])]
    world, fake, out = _run(script, {"kind": "events", "events": [{"type": "robot_idle", "t": 1.0}]}, monkeypatch)
    assert world.metrics["tool_calls"] == 8              # the initial state is not a tool call
    assert len(fake.requests) == 2
    assert any("limit of 8 tool calls" in m.get("text", "") for m in out)
    assert out[-1] == {"type": "agent_status", "thinking": False}


def test_review_run_returns_playbook_text(monkeypatch):
    old = agent.render_playbook(["[run 1] Batch orders for the same zone into one task."])
    reply = ("Two orders were late.\n<playbook>\n- [run 1] Batch orders for the same zone into one task.\n"
             "- [run 2] Assign urgent orders before anything else.\n</playbook>")
    fake = FakeClaude([_resp(SimpleNamespace(type="text", text=reply), stop="end_turn")])
    monkeypatch.setattr(agent, "_client", fake)
    result = {"scenario": "rush-hour", "run": 2, "score": 70.0, "passed": False, "metrics": {"resolved": 0.75}}
    new = asyncio.run(agent.review_run(result, [{"type": "order_created", "t": 0.0}], old))
    assert new.startswith("# Fleet playbook")
    assert agent.parse_rules(new) == ["[run 1] Batch orders for the same zone into one task.",
                                      "[run 2] Assign urgent orders before anything else."]
    sent = fake.requests[0]["messages"][0]["content"]
    assert "This is run 2" in sent and "order_created" in sent and "[run 1] Batch orders" in sent


def test_review_run_caps_rules_and_rejects_garbage(monkeypatch):
    many = "\n".join(f"- [run 1] rule {i}" for i in range(15))
    fake = FakeClaude([_resp(SimpleNamespace(type="text", text=f"<playbook>\n{many}\n</playbook>"), stop="end_turn"),
                       _resp(SimpleNamespace(type="text", text="no block here"), stop="end_turn")])
    monkeypatch.setattr(agent, "_client", fake)
    new = asyncio.run(agent.review_run({"run": 1}, [], ""))
    assert len(agent.parse_rules(new)) == 12
    try:
        asyncio.run(agent.review_run({"run": 1}, [], ""))
        assert False, "expected ValueError"
    except ValueError:
        pass
    assert "(no rules yet)" in agent.render_playbook([])
