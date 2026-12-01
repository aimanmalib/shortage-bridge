"""Replay one recorded run without an API key (PRD §4.6): the tools answer again, the model is not asked.

Usage: python -m eval.replay [TRACE] [--quiet]

1. Fresh databases are built from the seeds inside a temporary copy of config/ and systems/ (the repository is not touched).
2. Both plant apps start from that copy on the ports in config/ports.toml.
3. Both Synapse-generated MCP servers are opened over stdio, as the agent opens them.
4. Every tool call in the trace is sent again, in the recorded order, with the recorded arguments. Each result must be
   byte-for-byte the recorded one; a difference is printed and the exit code is 1.
5. The recorded answer is scored with the local oracle against the results that were just produced.

TRACE defaults to the run the viewer opens first (viewer/data/index.json: default question, default run). A question that
runs after the live update (Q4) needs a Synapse rebuild, so it cannot be replayed without a key: exit code 2.
Exit codes: 0 every result identical and oracle PASS · 1 a result differs or the oracle fails · 2 cannot replay.
"""
from __future__ import annotations

import argparse
import asyncio
import difflib
import json
import sys
import tempfile
from contextlib import AsyncExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eval.oracle import load_questions  # noqa: E402
from eval.score import load_trace, score  # noqa: E402

VIEWER_INDEX = ROOT / "viewer" / "data" / "index.json"
DIFF_LINES = 12

Caller = Callable[[str, dict], Awaitable[tuple[str, bool]]]


@dataclass
class Recorded:
    """One tool call as the trace recorded it."""
    id: str
    name: str
    input: dict
    output: str
    is_error: bool


@dataclass
class Replayed:
    call: Recorded
    output: str
    is_error: bool

    @property
    def same(self) -> bool:
        return self.output == self.call.output and self.is_error == self.call.is_error


def default_trace(index: Path = VIEWER_INDEX) -> Path:
    """The trace behind the run the viewer opens first."""
    data = json.loads(index.read_text(encoding="utf-8"))
    question = next(q for q in data["questions"] if q["id"] == data["default_question"])
    run = next(r for r in question["runs"] if r["run"] == question["default_run"])
    viewer_run = json.loads((index.parent / run["file"]).read_text(encoding="utf-8"))
    return ROOT / viewer_run["trace"]


def read_events(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def recorded_calls(events: list[dict]) -> list[Recorded]:
    return [Recorded(e["id"], e["name"], e.get("input") or {}, e.get("output", ""), bool(e.get("is_error")))
            for e in events if e.get("event") == "tool_call"]


def recorded_servers(events: list[dict]) -> list[dict]:
    return next((e.get("servers", []) for e in events if e.get("event") == "tools_list"), [])


async def replay_calls(calls: list[Recorded], caller: Caller) -> list[Replayed]:
    """Send every recorded call again, one after another, in the recorded order."""
    out = []
    for call in calls:
        output, is_error = await caller(call.name, call.input)
        out.append(Replayed(call, output, is_error))
    return out


def difference(item: Replayed) -> str:
    """A short unified diff between the recorded and the replayed result."""
    if item.output == item.call.output:
        return f"    is_error recorded {item.call.is_error}, now {item.is_error}"
    lines = list(difflib.unified_diff(item.call.output.splitlines(), item.output.splitlines(),
                                      "recorded", "replayed", lineterm="", n=1))
    more = len(lines) - DIFF_LINES
    return "\n".join("    " + line for line in lines[:DIFF_LINES]) + (f"\n    ... {more} more line(s)" if more > 0 else "")


def report(trace: Path, replayed: list[Replayed], scored: dict, quiet: bool = False) -> tuple[int, list[str]]:
    """Exit code and the lines to print: one per call, the differences, the oracle verdict and a summary."""
    lines, same = [], sum(r.same for r in replayed)
    for i, item in enumerate(replayed, 1):
        args = json.dumps(item.call.input, sort_keys=True)
        if not quiet or not item.same:
            lines.append(f"{i:>3}. {item.call.name} {args}: {'identical' if item.same else 'DIFFERENT'}")
        if not item.same:
            lines.append(difference(item))
    prov = (scored.get("provenance") or {}).get("pct", 0.0)
    wrong = [f for f, ok in (scored.get("fields") or {}).items() if not ok]
    verdict = "PASS" if scored.get("passed") else "FAIL"
    lines.append(f"oracle: {verdict} (correct {scored.get('correct')}, provenance {prov}%"
                 + (f", wrong: {', '.join(wrong)}" if wrong else "") + ")")
    lines.append(f"{same}/{len(replayed)} tool results identical · oracle {verdict} · {trace.relative_to(ROOT) if trace.is_relative_to(ROOT) else trace}")
    return (0 if same == len(replayed) and scored.get("passed") else 1), lines


async def _replay_live(calls: list[Recorded], known: dict) -> tuple[list[Replayed], list[dict]]:
    from agent.mcp_client import open_toolbox

    async with AsyncExitStack() as stack:
        box = await open_toolbox(stack, known=known)

        async def caller(name: str, args: dict) -> tuple[str, bool]:
            done = await box.call("replay", name, args)
            return done.output, done.is_error

        return await replay_calls(calls, caller), box.listing


def servers_line(recorded: list[dict], listing: list[dict]) -> str:
    now = {s["system"]: s for s in listing}
    parts = []
    for s in recorded:
        mine = now.get(s["system"], {})
        same_file = mine.get("server_sha256") == s.get("server_sha256")
        same_tools = sorted(mine.get("tools", [])) == sorted(s.get("tools", []))
        parts.append(f"{s['label']}: {len(mine.get('tools', []))} tools, "
                     f"{'same server file as recorded' if same_file else 'server file differs from the recording'}"
                     + ("" if same_tools else ", tool list differs"))
    return "servers: " + "; ".join(parts)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("trace", nargs="?", type=Path, help="runs/*.jsonl (default: the run the viewer opens first)")
    parser.add_argument("--quiet", action="store_true", help="print only differences and the summary")
    args = parser.parse_args(argv)
    trace = args.trace or default_trace()
    if not trace.is_file():
        print(f"no such trace: {trace}", file=sys.stderr)
        return 2
    events = read_events(trace)
    loaded = load_trace(trace)
    qid = loaded["question_id"]
    question = load_questions().get(qid)
    if question is None:
        print(f"{trace}: question {qid!r} is not in eval/questions.toml", file=sys.stderr)
        return 2
    if question.get("after_update"):
        print(f"{qid} runs after the live update, which rebuilds plant B's server with Synapse; replay a question "
              "asked before it (Q1 to Q3), or run demo/live_update.sh with a key", file=sys.stderr)
        return 2
    if loaded["answer"] is None:
        print(f"{trace}: the recorded run has no final answer to score", file=sys.stderr)
        return 2

    sys.path.insert(0, str(ROOT / "scripts"))
    import apps  # scripts/apps.py
    from eval.oracle import expected
    from eval.run_eval import app_env, make_workspace, reseed, workspace_systems
    from agent.config import systems

    calls = recorded_calls(events)
    print(f"replaying {len(calls)} tool call(s) of {qid} from {trace.relative_to(ROOT) if trace.is_relative_to(ROOT) else trace}; "
          "no model is asked, no API key is used")
    with tempfile.TemporaryDirectory(prefix="shortage-replay-") as tmp:
        ws = make_workspace(Path(tmp))
        known = workspace_systems(ws)
        dbs = {k: ws / "db" / Path(v["db"]).name for k, v in systems().items()}
        reseed(dbs)
        busy = [k for k, v in systems().items() if apps.listening(v["host"], v["port"])]
        if busy:
            print(f"port(s) already in use by {', '.join(busy)}: stop those apps first (scripts/apps.py stop), "
                  "the replay starts its own copies on fresh databases", file=sys.stderr)
            return 2
        try:
            apps.start(root=ws, env=app_env(dbs))
            replayed, listing = asyncio.run(_replay_live(calls, known))
        finally:
            apps.stop()
        reseed(dbs)  # the oracle reads the state the run started from
        outputs = {r.call.id: r.output for r in replayed}
        scored = score(loaded["answer"], expected(qid, dbs["plant_a_erp"], dbs["plant_b_inventory"]), outputs)
    print(servers_line(recorded_servers(events), listing))
    code, lines = report(trace, replayed, scored, quiet=args.quiet)
    print("\n".join(lines))
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
