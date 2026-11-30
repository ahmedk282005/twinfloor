"""Claude call + tool loop: the slow loop (SPEC §4/§5, interface in §11)."""
from __future__ import annotations

import json
import logging
import os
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
- The state in the trigger message is fresh, so you rarely need get_state. You have at most 8 tool calls \
per trigger, and the simulation keeps running while you think: act directly, and call independent tools \
in the same turn.
- The state lists every slot as id -> [sku, qty] and every zone as id -> type. Use those exact ids. \
"Packing 1" means the zone pack-1.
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


async def review_run(result: dict, event_log: list[dict], playbook: str) -> str:
    """Practice mode: returns the new playbook text (SPEC §7). Built in F3."""
    return playbook
