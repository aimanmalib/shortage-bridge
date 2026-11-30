"""Agent loop: Claude Messages API + the MCP tools of both plants, ending in the strict `final_answer` tool (PRD §4.4, K5).

Every question opens new MCP sessions and lists tools again (K8). Every request, response and tool call goes to a JSONL
trace in runs/; the agent keeps no database, cache or copy of plant data (K9).
"""
from __future__ import annotations

import asyncio
import json
import time
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from agent.config import ROOT, client_config_sha256
from agent.mcp_client import open_toolbox
from agent.schema import answer_problems, final_answer_tool

# The model does not see tool_use ids on its own (measured on the first Q1 run, D9), so each result names its call id.
CALL_ID_PREFIX = "tool_call_id: "


@dataclass
class RunResult:
    question_id: str
    answer: dict | None = None
    problems: list[str] = field(default_factory=list)
    error: str | None = None
    models: list[str] = field(default_factory=list)
    usage: dict = field(default_factory=dict)
    usd: float | None = 0.0
    tool_calls: int = 0
    wall_s: float = 0.0
    trace: str = ""

    @property
    def ok(self) -> bool:
        return self.answer is not None and not self.problems and self.error is None


class Trace:
    """Append-only JSONL trace of one run."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._fh = path.open("w", encoding="utf-8")

    def event(self, kind: str, **data) -> None:
        line = {"ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), "event": kind, **data}
        self._fh.write(json.dumps(line, default=str) + "\n")
        self._fh.flush()

    def close(self) -> None:
        self._fh.close()


def _dump(block) -> dict:
    return block.model_dump(mode="json", exclude_none=True) if hasattr(block, "model_dump") else dict(block)


def usage_dict(usage) -> dict:
    keys = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    return {k: int(getattr(usage, k, 0) or 0) for k in keys}


def cost_usd(model: str, usage: dict, pricing: dict) -> float | None:
    price = pricing.get(model)
    if price is None:
        return None
    return (usage["input_tokens"] * price["input"] + usage["output_tokens"] * price["output"]
            + usage["cache_creation_input_tokens"] * price["cache_write"]
            + usage["cache_read_input_tokens"] * price["cache_read"]) / 1_000_000


def request_kwargs(settings: dict, system: str, tools: list[dict], messages: list) -> dict:
    model, fallback = settings["model"], settings.get("fallback", {})
    kwargs = {"model": model["name"], "max_tokens": model["max_tokens"], "system": system, "tools": tools,
              "messages": messages, "tool_choice": {"type": settings["tools"]["tool_choice"]},
              "output_config": {"effort": model["effort"]}}
    if model.get("thinking", "default") != "default":
        kwargs["thinking"] = {"type": model["thinking"]}
    if fallback.get("enabled"):
        kwargs["betas"] = [fallback["beta"]]
        kwargs["fallbacks"] = fallback["fallbacks"]
    return kwargs


def progress_line(call) -> str:
    """One line per tool call for the live view, e.g. `plant B  get_item_stock(code=KB-30588)  41 ms`."""
    args = ", ".join(f"{k}={v}" for k, v in call.input.items())
    tool = call.name.split("__", 1)[-1]
    flag = "  ERROR" if call.is_error else ""
    return f"  plant {call.system}  {tool}({args})  {call.ms:.0f} ms{flag}"


def trace_path(trace_dir: Path, question_id: str) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    return trace_dir / f"ask-{question_id}-{stamp}.jsonl"


async def run_question(question_id: str, question: str, client, settings: dict, *, trace_dir: Path,
                       opener=open_toolbox, keys: list[str] | None = None, label: str = "ask",
                       progress=None) -> RunResult:
    """Answer one question. `client` is an AsyncAnthropic (or a fake with the same `beta.messages.create`).

    `progress`, when given, is called with one short line per tool call (plant, tool, arguments); the CLI prints it so a
    live demo shows the calls as they happen. It never changes the answer or the trace.
    """
    tools_cfg, prompt_cfg = settings["tools"], settings["prompt"]
    system = (ROOT / prompt_cfg["system_file"]).read_text(encoding="utf-8")
    result = RunResult(question_id, usage={k: 0 for k in usage_dict(None)})
    trace = Trace(trace_path(trace_dir, question_id))
    result.trace = str(trace.path.relative_to(ROOT) if trace.path.is_relative_to(ROOT) else trace.path)
    start = time.monotonic()
    call_ids: set[str] = set()
    try:
        async with AsyncExitStack() as stack:
            box = await opener(stack, keys)
            final_name = tools_cfg["final_answer_tool"]
            tools = box.tools + [final_answer_tool(final_name, tools_cfg["strict"])]
            trace.event("start", label=label, question_id=question_id, question=question, model=settings["model"],
                        fallback=settings.get("fallback", {}), client_config_sha256=client_config_sha256())
            trace.event("tools_list", servers=box.listing, tool_names=[t["name"] for t in tools])
            messages: list = [{"role": "user", "content": question}]
            for turn in range(tools_cfg["max_turns"]):
                response = await client.beta.messages.create(**request_kwargs(settings, system, tools, messages))
                usage = usage_dict(response.usage)
                for k in usage:
                    result.usage[k] += usage[k]
                turn_usd = cost_usd(response.model, usage, settings.get("pricing", {}))
                result.usd = None if result.usd is None or turn_usd is None else result.usd + turn_usd
                if response.model not in result.models:
                    result.models.append(response.model)
                trace.event("response", turn=turn, model=response.model, stop_reason=response.stop_reason,
                            usage=usage, usd=turn_usd, content=[_dump(b) for b in response.content])
                if response.stop_reason == "refusal":
                    result.error = "refusal"
                    break
                messages.append({"role": "assistant", "content": response.content})
                uses = [b for b in response.content if getattr(b, "type", "") == "tool_use"]
                if not uses:
                    messages.append({"role": "user", "content": prompt_cfg["nudge"]})
                    continue
                data_uses = [u for u in uses if u.name != final_name]
                calls = await asyncio.gather(*(box.call(u.id, u.name, dict(u.input)) for u in data_uses))
                replies = []
                for call in calls:
                    call_ids.add(call.id)
                    result.tool_calls += 1
                    trace.event("tool_call", turn=turn, id=call.id, name=call.name, system=call.system,
                                input=call.input, output=call.output, is_error=call.is_error, ms=call.ms)
                    if progress is not None:
                        progress(progress_line(call))
                    replies.append({"type": "tool_result", "tool_use_id": call.id, "is_error": call.is_error,
                                    "content": f"{CALL_ID_PREFIX}{call.id}\n{call.output}"})
                finals = [u for u in uses if u.name == final_name]
                if finals:
                    answer = dict(finals[-1].input)
                    problems = answer_problems(answer, call_ids)
                    trace.event("final_answer", turn=turn, id=finals[-1].id, answer=answer, problems=problems)
                    if not problems or turn == tools_cfg["max_turns"] - 1:
                        result.answer, result.problems = answer, problems
                        break
                    replies.append({"type": "tool_result", "tool_use_id": finals[-1].id, "is_error": True,
                                    "content": "Answer rejected: " + "; ".join(problems)})
                messages.append({"role": "user", "content": replies})
            else:
                result.error = f"no final_answer within {tools_cfg['max_turns']} turns"
    except Exception as exc:
        result.error = f"{type(exc).__name__}: {exc}"
    finally:
        result.wall_s = round(time.monotonic() - start, 3)
        trace.event("end", ok=result.ok, error=result.error, problems=result.problems, models=result.models,
                    usage=result.usage, usd=result.usd, tool_calls=result.tool_calls, wall_s=result.wall_s)
        trace.close()
    return result
