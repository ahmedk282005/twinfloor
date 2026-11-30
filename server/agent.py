"""Claude call + tool loop: the slow loop (SPEC §4/§5, interface in §11)."""
from __future__ import annotations

import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Awaitable, Callable

import anthropic

from server.sim import World
from server.tools import TOOL_SCHEMAS, run_tool

log = logging.getLogger("twinfloor.agent")
PLAYBOOK = Path(__file__).resolve().parent.parent / "data" / "playbook.md"
MAX_TOOL_CALLS = 8          # per trigger (SPEC §4)
MAX_TOKENS = 4096

SYSTEM_PROMPT = """You are the shift manager of a warehouse robot fleet in a simulation. You receive the \
current state and a trigger. Act only through your tools. Plan efficiently: give each robot a complete \
task (go to slot, pick, go to the drop zone, drop), batch items for the same order and the same zone when \
capacity allows, prefer the closest robot with enough battery, and send robots to charge before they drop \
below 20%. Urgent orders come first. If stock is not enough, deliver what exists and call report_shortage. \
When something fails, reassign the work. After acting, call `say` once with a one-sentence summary for the \
operator. Follow the playbook rules below.

How this warehouse works:
- The state in the trigger message is fresh and complete, so you rarely need get_state. You have at \
most 8 tool calls per trigger: spend them on assign_task, and call independent tools in the same turn.
- The state already lists every slot as id -> [sku, qty], every zone as id -> type, and every robot's \
position. Read slots and stock from there; do not spend tool calls on find_sku for that. Use find_sku \
only when exact driving distances decide the answer. Use those exact ids. "Packing 1" means the zone \
pack-1.
- Orders often arrive in waves with tight time limits. Put several orders for the same packing zone \
into one task (pick, pick, ..., drop) while the total stays within the robot's capacity: one drop in a \
zone credits every open order waiting there for those items. Spread the rest over all free robots at \
once instead of one order per trigger.
- cancel_task on a charging robot stops the charge early, if work is waiting and it has enough battery.
- assign_task queues behind the robot's current task. A robot that already has work for an order does \
not need the same work assigned again.
- A drop only credits an order inside its packing zone, so pass `order` when the task belongs to one. An \
operator request with no order id is fine without `order`.
- report_shortage is refused until everything that exists has been delivered; if that happens, deliver \
first and report on a later trigger.
- If the operator asks a question, answer it with `say` and change nothing.
- If a tool returns an error, read it, correct the call, and try again once.

Playbook:
{playbook}"""

_client: anthropic.AsyncAnthropic | None = None


def get_client() -> anthropic.AsyncAnthropic:
    """Created on first use; the API key comes from the environment only."""
    global _client
    if _client is None:
        _client = anthropic.AsyncAnthropic(timeout=90.0)
    return _client


def _system_prompt() -> str:
    try:
        playbook = PLAYBOOK.read_text().strip()
    except OSError:
        playbook = "(no playbook file)"
    return SYSTEM_PROMPT.format(playbook=playbook)


def _trigger_text(world: World, trigger: dict) -> str:
    try:                       # not through run_tool: the initial state is not a tool call (§7 metric)
        state = json.dumps(world.summary(), separators=(",", ":"))
    except Exception as exc:
        state = f"(state unavailable: {exc})"
    if trigger.get("kind") == "command":
        what = f"Operator command: {trigger.get('text', '')}"
    else:
        what = "Simulator events:\n" + "\n".join(
            json.dumps(e, separators=(",", ":")) for e in trigger.get("events", []))
    return f"Current state:\n{state}\n\n{what}"


def _short(value, limit: int = 90) -> str:
    text = json.dumps(value, separators=(",", ":")) if not isinstance(value, str) else value
    return text if len(text) <= limit else text[: limit - 1] + "…"


async def handle_trigger(world: World, trigger: dict,
                         emit: Callable[[dict], Awaitable[None]]) -> None:
    """trigger: {"kind": "command", "text": ...} or {"kind": "events", "events": [...]}.
    emit sends a message to the browser, e.g. {"type": "log", ...}."""
    model = os.environ.get("AGENT_MODEL") or "claude-fable-5-2"
    effort = os.environ.get("AGENT_EFFORT", "low")      # set AGENT_EFFORT= (empty) to leave it out
    extra = {"output_config": {"effort": effort}} if effort else {}
    messages: list[dict] = [{"role": "user", "content": _trigger_text(world, trigger)}]
    system = _system_prompt()
    tool_calls = 0
    said = False               # once `say` ran, a closing text block would only repeat it
    started = time.monotonic()

    async def say(text: str, **more) -> None:
        await emit({"type": "log", "source": "agent", "text": text, **more})

    await emit({"type": "agent_status", "thinking": True})
    try:
        while True:
            try:
                resp = await get_client().messages.create(
                    model=model, max_tokens=MAX_TOKENS, system=system,
                    tools=TOOL_SCHEMAS, messages=messages, **extra)
            except anthropic.AuthenticationError:
                await say("agent error: the API key was rejected (check ANTHROPIC_API_KEY in .env)")
                return
            except anthropic.NotFoundError:
                await say(f"agent error: model {model!r} not found (check AGENT_MODEL in .env)")
                return
            except anthropic.RateLimitError:
                await say("agent error: rate limited by the API, try again in a moment")
                return
            except anthropic.APIStatusError as exc:
                await say(f"agent error: API returned {exc.status_code}: {_short(exc.message, 200)}")
                return
            except anthropic.APIConnectionError:
                await say("agent error: could not reach the Anthropic API (network?)")
                return

            usage = resp.usage
            log.info("claude call model=%s stop=%s in=%s out=%s tool_calls_so_far=%s",
                     model, resp.stop_reason, usage.input_tokens, usage.output_tokens, tool_calls)

            if resp.stop_reason == "refusal":
                await say("The model declined this request.")
                return

            uses = []
            final = resp.stop_reason != "tool_use"
            for block in resp.content:
                if block.type == "text" and block.text.strip() and not (final and said):
                    await say(block.text.strip(), kind="reasoning")
                elif block.type == "tool_use":
                    uses.append(block)
            if resp.stop_reason != "tool_use" or not uses:
                if resp.stop_reason == "max_tokens":
                    await say("agent stopped: the reply was cut off (max_tokens)")
                return

            # Thinking and tool_use blocks go back unchanged; all results in one user message.
            messages.append({"role": "assistant", "content": resp.content})
            results = []
            for use in uses:
                if tool_calls >= MAX_TOOL_CALLS:
                    result = {"error": f"tool call limit ({MAX_TOOL_CALLS}) reached for this trigger"}
                else:
                    tool_calls += 1
                    result = run_tool(world, use.name, use.input)
                failed = isinstance(result, dict) and "error" in result
                if use.name == "say" and not failed:
                    said = True
                    await say(str(use.input.get("text", "")), kind="say", tool="say",
                              args=use.input, result=result)
                else:
                    text = f"{use.name}({_short(use.input)})" + (f" → error: {result['error']}" if failed else "")
                    await say(text, kind="tool", tool=use.name, args=use.input, result=result, error=failed)
                results.append({"type": "tool_result", "tool_use_id": use.id,
                                "content": json.dumps(result, separators=(",", ":")), "is_error": failed})
            messages.append({"role": "user", "content": results})
            if tool_calls >= MAX_TOOL_CALLS:
                await say(f"agent stopped: reached the limit of {MAX_TOOL_CALLS} tool calls for this trigger")
                return
    finally:
        log.info("trigger %s done: %s tool calls, %.1fs", trigger.get("kind"), tool_calls,
                 time.monotonic() - started)
        await emit({"type": "agent_status", "thinking": False})


PLAYBOOK_HEADER = """# Fleet playbook

Rules the fleet manager has learned from practice runs. Practice mode adds, changes and removes rules \
here (max 12). Each rule says which run it came from.
"""
MAX_RULES = 12
RULE_RE = re.compile(r"^\s*[-*]\s*(\[run \d+\].*\S)\s*$")

REVIEW_PROMPT = """You coach the shift manager of a simulated warehouse robot fleet. The manager is an AI \
that reads a short playbook of written rules before every decision and acts through these tools: \
find_sku, assign_task (ordered steps move_to / pick / drop; several picks before one drop while within \
the robot's capacity; a drop in a packing zone credits every open order waiting there), cancel_task, \
send_to_charge, report_shortage, say. It gets at most 8 tool calls per decision.

You get the result of one practice run, the simulator's event log and the current playbook. Work out \
what cost score in this run (unresolved or late orders, wasted trips, idle robots, batteries, failed \
tasks, wasted tool calls) and what rule would prevent it next time.

Return the complete new rule list between <playbook> and </playbook>, one rule per line, each line as:
- [run N] rule text
Requirements:
- Change at most 3 rules per run (add, reword or remove). Leave every other rule exactly as it is, \
including its [run N] tag. Tag new or reworded rules with this run's number.
- At most 12 rules in total. Remove rules the run shows did not help or that duplicate another rule.
- A rule is one concrete, checkable instruction the manager can act on with its tools, general enough \
to help in other scenarios too. No order ids or robot ids from this run.
- If the run gives no evidence for a change, return the rules unchanged. Do not invent problems.
Before the <playbook> block, write two or three sentences on what went wrong and why you chose these \
changes."""


def parse_rules(text: str) -> list[str]:
    return [m.group(1) for line in text.splitlines() if (m := RULE_RE.match(line))]


def render_playbook(rules: list[str]) -> str:
    body = "\n".join(f"- {r}" for r in rules) if rules else "(no rules yet)"
    return f"{PLAYBOOK_HEADER}\n{body}\n"


async def review_run(result: dict, event_log: list[dict], playbook: str) -> str:
    """Practice mode: one Claude call, returns the new playbook text (SPEC §7).
    Raises if the call fails or the reply can't be read, so the caller keeps the old playbook."""
    model = os.environ.get("AGENT_MODEL") or "claude-fable-5-2"
    effort = os.environ.get("AGENT_REVIEW_EFFORT", "medium")
    extra = {"output_config": {"effort": effort}} if effort else {}
    run = result.get("run", 1)
    old_rules = parse_rules(playbook)
    brief = {k: result.get(k) for k in ("scenario", "title", "run", "score", "passed", "checks", "metrics")}
    events = "\n".join(json.dumps(e, separators=(",", ":")) for e in event_log)
    user = (f"This is run {run}.\n\nResult:\n{json.dumps(brief, separators=(',', ':'))}\n\n"
            f"Score = 60·resolved + 20·max(0, 1 − sim_time/time_limit) + 10·(no collisions) + 10·(battery limit kept).\n\n"
            f"Event log (simulated seconds in \"t\"):\n{events or '(empty)'}\n\n"
            f"Current rules:\n" + ("\n".join(f"- {r}" for r in old_rules) or "(no rules yet)"))
    resp = await get_client().messages.create(
        model=model, max_tokens=MAX_TOKENS, system=REVIEW_PROMPT,
        messages=[{"role": "user", "content": user}], **extra)
    log.info("review call model=%s stop=%s in=%s out=%s", model, resp.stop_reason,
             resp.usage.input_tokens, resp.usage.output_tokens)
    if resp.stop_reason == "refusal":
        raise ValueError("the model declined the playbook review")
    text = "".join(b.text for b in resp.content if b.type == "text")
    match = re.search(r"<playbook>(.*?)</playbook>", text, re.S)
    if not match:
        raise ValueError("playbook review reply had no <playbook> block")
    rules = parse_rules(match.group(1))
    if not rules and match.group(1).strip() and "no rules" not in match.group(1).lower():
        raise ValueError("playbook review reply had no readable rules")
    return render_playbook(rules[:MAX_RULES])
