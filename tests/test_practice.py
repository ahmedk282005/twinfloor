"""Practice runner over the real WebSocket, with a fake agent (no API calls)."""
import json

from fastapi.testclient import TestClient

from server import agent, main, practice, scenarios


def test_practice_runs_update_the_playbook(tmp_path, monkeypatch):
    playbook = tmp_path / "playbook.md"
    playbook.write_text("# Fleet playbook\n\n(no rules yet)\n")
    calls = {"paused": [], "reviews": []}

    async def fake_handle_trigger(world, trigger, emit):
        calls["paused"].append(main.hub.held(world) and main.hub.state_message()["paused_by"] == "agent")
        assert trigger["kind"] == "events" and trigger["events"]
        scenarios.greedy_step(world, trigger["events"])

    async def fake_review_run(result, event_log, text):
        calls["reviews"].append((result["run"], result["score"], len(event_log)))
        if result["run"] == 2:
            raise RuntimeError("review exploded")            # must not stop the practice
        return text.replace("(no rules yet)\n", "") + f"- rule from run {result['run']}\n"

    monkeypatch.setattr(agent, "handle_trigger", fake_handle_trigger)
    monkeypatch.setattr(agent, "review_run", fake_review_run)
    monkeypatch.setattr(practice, "PLAYBOOK", playbook)
    monkeypatch.setattr(practice, "PRACTICE_SPEED", 400.0)

    results, logs = [], []
    with TestClient(main.app) as client, client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "scene"
        ws.send_text(json.dumps({"type": "run_scenario", "id": "morning-orders", "mode": "practice", "runs": 3}))
        while len(results) < 3:
            msg = ws.receive_json()
            if msg["type"] == "run_result":
                results.append(msg)
            elif msg["type"] == "log":
                logs.append(msg["text"])
        while not any(text.startswith("practice finished") for text in logs):
            msg = ws.receive_json()
            if msg["type"] == "log":
                logs.append(msg["text"])

    assert [r["run"] for r in results] == [1, 2, 3]
    assert all(r["mode"] == "practice" and r["scenario"] == "morning-orders" for r in results)
    assert calls["paused"] and all(calls["paused"])          # the sim stands still while the agent thinks
    assert all(r["metrics"]["agent_calls"] > 0 for r in results)
    # same strategy, same seed, paused clock: every run gets the same score
    assert len({r["score"] for r in results}) == 1 and 0 < results[0]["score"] <= 100
    assert "+- rule from run 1" in results[0]["playbook_diff"]
    assert results[1]["playbook_diff"] == ""                 # the failed review left the playbook alone
    assert "+- rule from run 3" in results[2]["playbook_diff"]
    assert playbook.read_text().endswith("- rule from run 1\n- rule from run 3\n")
    assert any("playbook review failed: review exploded" in text for text in logs)
    assert [c[0] for c in calls["reviews"]] == [1, 2, 3] and all(c[2] > 0 for c in calls["reviews"])


def test_a_waiting_agent_call_never_lands_in_the_next_run(monkeypatch):
    """Events from an old World are dropped if a reset or a new run happened while the call waited."""
    import asyncio

    seen = []

    async def fake_handle_trigger(world, trigger, emit):
        seen.append((world, trigger["kind"]))

    monkeypatch.setattr(agent, "handle_trigger", fake_handle_trigger)

    async def scenario():
        hub = main.Hub()
        old = hub.world
        await hub.agent_lock.acquire()                       # another call is in flight
        waiting_events = asyncio.create_task(hub.run_agent({"kind": "events", "events": [{"type": "robot_idle"}]}, old))
        waiting_command = asyncio.create_task(hub.run_agent({"kind": "command", "text": "status?"}, old))
        await asyncio.sleep(0)
        hub.reset(scenarios.load_scenarios()["morning-orders"], "greedy")
        hub.agent_lock.release()
        await asyncio.gather(waiting_events, waiting_command)
        return hub, old

    hub, old = asyncio.run(scenario())
    assert seen == [(hub.world, "command")]                  # the stale events were dropped
    assert old.metrics["agent_calls"] == 0 and hub.world.metrics["agent_calls"] == 1


def test_live_sim_stands_still_while_the_agent_thinks(monkeypatch):
    """Live runs: no ticks during a Claude call; `paused_by` tells the UI why; operator pause survives."""
    import time

    thinking = {"calls": 0}

    async def slow_handle_trigger(world, trigger, emit):
        import asyncio
        thinking["calls"] += 1
        thinking["t_before"] = world.t
        await asyncio.sleep(0.5)
        thinking["t_after"] = world.t
        if thinking["calls"] == 2:
            raise RuntimeError("agent exploded")             # the sim must still resume

    monkeypatch.setattr(agent, "handle_trigger", slow_handle_trigger)

    def states(ws, seconds):
        seen, end = [], time.time() + seconds
        while time.time() < end:
            msg = ws.receive_json()
            if msg["type"] == "state":
                seen.append(msg)
        return seen

    with TestClient(main.app) as client, client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "scene"
        ws.send_text(json.dumps({"type": "run_scenario", "id": "morning-orders", "mode": "live"}))
        first = states(ws, 1.2)                              # wave 1 at t=0 triggers the agent at once
        assert any(s["paused_by"] == "agent" and s["paused"] for s in first)
        assert thinking["t_before"] == thinking["t_after"]   # the clock did not move during the call
        assert first[-1]["paused_by"] is None and not first[-1]["paused"] and first[-1]["t"] > thinking["t_after"]

        ws.send_text(json.dumps({"type": "command", "text": "status?"}))     # second call, raises
        ws.send_text(json.dumps({"type": "control", "action": "pause"}))     # operator pauses meanwhile
        later = states(ws, 1.2)
        assert thinking["calls"] >= 2
        assert later[-1]["paused"] and later[-1]["paused_by"] == "operator"  # agent finishing did not resume
        assert later[-1]["t"] == later[-2]["t"]
        ws.send_text(json.dumps({"type": "control", "action": "resume"}))
        resumed = states(ws, 0.6)
        assert resumed[-1]["paused_by"] is None and resumed[-1]["t"] > later[-1]["t"]
