"""Replay recorded runs without an API key (PRD §4.6): the tools answer again, the model is not asked.

Usage: python -m eval.replay [TRACE | QUESTION_ID] [--quiet]
       python -m eval.replay --live-update [NAME] [--quiet]

1. Fresh databases are built from the seeds inside a temporary copy of config/ and systems/ (the repository is not touched).
2. Both plant apps start from that copy on the ports in config/ports.toml.
3. Both Synapse-generated MCP servers are opened over stdio, as the agent opens them.
4. Every tool call in the trace is sent again, in the recorded order, with the recorded arguments. Each result must be
   byte-for-byte the recorded one; a difference is printed and the exit code is 1.
5. The recorded answer is scored with the local oracle against the results that were just produced.

TRACE defaults to the run the viewer opens first (viewer/data/index.json); a question id (Q2, Q4) picks that question's
default run. A trace of a held-out question replays the same way (question files: config/eval.toml [replay]).

A question asked after a live update (Q4) is replayed in a copy that has the update: the update's patch is applied to the
plant's app with `git apply`, and the plant's server is the file Synapse wrote when the update was recorded
(`recorded_server` in config/endpoints.toml). Synapse is not run, so this needs no key and no Node.js. The line "same
server file as recorded" compares that file's SHA-256 with the one the trace wrote down when the run was made.

--live-update replays an update end to end: the question before it, the update, the same question after it, then what
changed in the tool lists and in the answer. NAME is a live update with a recorded server (default: the first one).
Exit codes: 0 every result identical and oracle PASS · 1 a result differs or the oracle fails · 2 cannot replay.
"""
from __future__ import annotations

import argparse
import asyncio
import difflib
import json
import shutil
import subprocess
import sys
import tempfile
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Awaitable, Callable

ROOT = Path(__file__).resolve().parents[1]
for _extra in (ROOT, ROOT / "scripts"):
    if str(_extra) not in sys.path:
        sys.path.insert(0, str(_extra))

import live_updates  # noqa: E402  scripts/live_updates.py
from agent.config import load_toml, systems  # noqa: E402
from eval.oracle import load_questions  # noqa: E402
from eval.score import load_trace, score  # noqa: E402

VIEWER_INDEX = ROOT / "viewer" / "data" / "index.json"
SERVER_FILE = "synapse_auto_server.py"
DIFF_LINES = 12
# Answer fields compared before and after a live update (the narrative and the evidence list always differ).
CHANGE_FIELDS = ("plant_b_code", "usable_qty_ea", "lots", "bins", "eta", "covered_work_orders")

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


def default_trace(index: Path = VIEWER_INDEX, question_id: str | None = None) -> Path:
    """The trace behind the run the viewer opens first, or behind the default run of `question_id`. KeyError when the
    viewer has no such question."""
    data = json.loads(index.read_text(encoding="utf-8"))
    wanted = question_id or data["default_question"]
    question = next((q for q in data["questions"] if q["id"] == wanted), None)
    if question is None:
        raise KeyError(wanted)
    run = next(r for r in question["runs"] if r["run"] == question["default_run"])
    viewer_run = json.loads((index.parent / run["file"]).read_text(encoding="utf-8"))
    return ROOT / viewer_run["trace"]


def question_files() -> list[Path]:
    return [ROOT / name for name in load_toml("eval.toml")["replay"]["question_files"]]


def all_questions() -> dict[str, dict]:
    """Every question the replay knows, the first file winning when an id repeats."""
    found: dict[str, dict] = {}
    for path in question_files():
        for qid, question in load_questions(path).items():
            found.setdefault(qid, question)
    return found


def update_for(question_id: str, updates: dict[str, dict] | None = None) -> tuple[str, dict] | None:
    """The live update that asks this question (config/endpoints.toml `ask`), as (name, update)."""
    for name, update in (live_updates.load() if updates is None else updates).items():
        if update["ask"] == question_id:
            return name, update
    return None


def question_before(question_id: str, questions: dict[str, dict]) -> str | None:
    """The question with the same words that is asked before the update (Q1 for Q4)."""
    text = questions[question_id]["text"]
    return next((qid for qid, q in questions.items() if not q.get("after_update") and q["text"] == text), None)


def prepare_update(workspace: Path, update: dict) -> Path:
    """Bring a workspace copy to the state after a live update: its patch applied to the plant's app, and the server
    Synapse generated for it at the path the client always opens. Returns that server path."""
    subprocess.run(["git", "apply", str(ROOT / update["patch"])], cwd=workspace, check=True,
                   env=live_updates.clean_git_env())
    target = workspace / systems()[update["system"]]["dir"] / SERVER_FILE
    shutil.copyfile(ROOT / update["recorded_server"], target)
    return target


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
    lines.append(f"{same}/{len(replayed)} tool results identical · oracle {verdict} · {shown(trace)}")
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


@dataclass
class Outcome:
    """What one replay found; `code` is the exit code. The rest feeds the before/after summary of --live-update."""
    code: int
    question_id: str = ""
    answer: dict = field(default_factory=dict)
    listing: list[dict] = field(default_factory=list)
    recorded: list[dict] = field(default_factory=list)
    config_sha: str = ""


def shown(path: Path) -> str:
    return str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)


def cannot(message: str) -> Outcome:
    print(message, file=sys.stderr)
    return Outcome(2)


def replay_trace(trace: Path, quiet: bool = False) -> Outcome:
    """Replay one trace in its own temporary copy and print the result."""
    if not trace.is_file():
        return cannot(f"no such trace: {trace}")
    events = read_events(trace)
    loaded = load_trace(trace)
    qid = loaded["question_id"]
    question = all_questions().get(qid)
    if question is None:
        return cannot(f"{trace}: question {qid!r} is not in {', '.join(shown(p) for p in question_files())}")
    update = None
    if question.get("after_update"):
        update = update_for(qid)
        if update is None or not update[1].get("recorded_server"):
            return cannot(f"{qid} runs after a live update, and config/endpoints.toml names no recorded server for it; "
                          "run demo/live_update.sh with a key instead")
        if not shutil.which("git"):
            return cannot(f"{qid} runs after a live update; applying its patch to the temporary copy needs git")
    if loaded["answer"] is None:
        return cannot(f"{trace}: the recorded run has no final answer to score")

    import apps  # scripts/apps.py
    import seed  # scripts/seed.py
    from eval.run_eval import app_env, make_workspace, oracle_answer, workspace_systems

    calls = recorded_calls(events)
    print(f"replaying {len(calls)} tool call(s) of {qid} from {shown(trace)}; no model is asked, no API key is used")
    with tempfile.TemporaryDirectory(prefix="shortage-replay-") as tmp:
        ws = make_workspace(Path(tmp))
        if update is not None:
            name, settings = update
            prepare_update(ws, settings)
            print(f"live update '{name}': {settings['patch']} applied to the copy of {settings['system']}; its server is "
                  f"{settings['recorded_server']}, the file Synapse wrote when the update was recorded (Synapse is not run)")
        known = workspace_systems(ws)
        dbs = {k: ws / "db" / Path(v["db"]).name for k, v in systems().items()}

        def fresh_databases() -> None:
            for key, path in dbs.items():  # from the copy's seeds: an update's patch may bring rows
                seed.build(Path(known[key]["dir"]) / "seed.sql", path)

        fresh_databases()
        busy = [k for k, v in systems().items() if apps.listening(v["host"], v["port"])]
        if busy:
            return cannot(f"port(s) already in use by {', '.join(busy)}: stop those apps first (scripts/apps.py stop), "
                          "the replay starts its own copies on fresh databases")
        try:
            apps.start(root=ws, env=app_env(dbs))
            replayed, listing = asyncio.run(_replay_live(calls, known))
        finally:
            apps.stop()
        fresh_databases()  # the oracle reads the state the run started from
        outputs = {r.call.id: r.output for r in replayed}
        scored = score(loaded["answer"], oracle_answer(question, dbs["plant_a_erp"], dbs["plant_b_inventory"]), outputs)
    print(servers_line(recorded_servers(events), listing))
    code, lines = report(trace, replayed, scored, quiet=quiet)
    print("\n".join(lines))
    start = next((e for e in events if e.get("event") == "start"), {})
    return Outcome(code, qid, loaded["answer"], listing, recorded_servers(events), start.get("client_config_sha256", ""))


def change_lines(before: Outcome, after: Outcome) -> list[str]:
    """What the update changed: each plant's tool list, the server path and client configuration, the answer."""
    lines = []
    now = {s["system"]: s for s in after.listing}
    for server in before.listing:
        old, new = sorted(server["tools"]), sorted(now.get(server["system"], {}).get("tools", []))
        gained = [name for name in new if name not in old]
        lines.append(f"plant {server['label']}: {len(old)} tool(s) before, {len(new)} after"
                     + (f"; new: {', '.join(gained)}" if gained else ""))
    paths = [[s.get("server") for s in o.recorded] for o in (before, after)]
    lines.append("server files in the two recordings: " + ("the same paths" if paths[0] == paths[1] else "different paths")
                 + "; client configuration hash: "
                 + ("the same" if before.config_sha and before.config_sha == after.config_sha else "different"))
    lines.append(f"answer, {before.question_id} -> {after.question_id}:")
    for name in CHANGE_FIELDS:
        old, new = before.answer.get(name), after.answer.get(name)
        lines.append(f"  {name}: " + (f"{json.dumps(old)} -> {json.dumps(new)}" if old != new else f"{json.dumps(old)} (same)"))
    was = {item["lot"] for item in before.answer.get("excluded", [])}
    for item in after.answer.get("excluded", []):
        if item["lot"] not in was:
            lines.append(f"  left out after the update: {item['lot']} ({item['reason']})")
    return lines


def replay_update(name: str | None, quiet: bool = False) -> int:
    """Before the update, the update, after it, what changed. Each half runs in its own fresh copy."""
    updates, questions = live_updates.load(), all_questions()
    name = name or next((n for n, u in updates.items() if u.get("recorded_server")), None)
    update = updates.get(name or "")
    after_id = update["ask"] if update else None
    if update is None or not update.get("recorded_server") or not questions.get(after_id, {}).get("after_update"):
        with_server = [n for n, u in updates.items() if u.get("recorded_server")]
        return cannot(f"no recorded live update named {name!r}; recorded: {', '.join(with_server) or 'none'}").code
    before_id = question_before(after_id, questions)
    try:
        traces = [default_trace(question_id=qid) for qid in (before_id, after_id)]
    except KeyError as exc:
        return cannot(f"the viewer data has no recorded run of {exc.args[0]}").code
    print(f"\n==== 1 of 3 · before the update: {before_id} ====")
    before = replay_trace(traces[0], quiet)
    if before.code == 2:
        return 2
    print(f"\n==== 2 of 3 · live update '{name}', then the same question: {after_id} ====")
    after = replay_trace(traces[1], quiet)
    if after.code == 2:
        return 2
    print("\n==== 3 of 3 · what changed ====")
    print("\n".join(change_lines(before, after)))
    ok = before.code == 0 and after.code == 0
    print("both replays: every tool result identical, oracle PASS" if ok else "a replay FAILED: see above")
    return 0 if ok else 1


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("trace", nargs="?", help="runs/*.jsonl or a question id (default: the run the viewer opens first)")
    parser.add_argument("--live-update", nargs="?", const="", default=None, metavar="NAME",
                        help="replay a recorded live update: before, the update, after (no NAME = the first recorded one)")
    parser.add_argument("--quiet", action="store_true", help="print only differences and the summary")
    args = parser.parse_args(argv)
    if args.live_update is not None:
        if args.trace:
            return cannot("--live-update picks its own two traces; give no TRACE with it").code
        return replay_update(args.live_update or None, args.quiet)
    if args.trace is None:
        trace = default_trace()
    elif not Path(args.trace).is_file() and args.trace in all_questions():
        try:
            trace = default_trace(question_id=args.trace)
        except KeyError:
            return cannot(f"the viewer data has no recorded run of {args.trace}; give a trace file from runs/").code
    else:
        trace = Path(args.trace)
    return replay_trace(trace, args.quiet).code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
