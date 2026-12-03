"""Evaluation harness (PRD §3, §8): N runs of the frozen questions, each scored against the oracle.

Usage: python -m eval.run_eval [Q1 Q2 ...] [--questions FILE] [--n N] [--label NAME] [--ablation] [--dry-run]

Everything runs inside a temporary workspace that is deleted at the end: a copy of config/ and systems/, fresh databases
built from the seeds (rebuilt before every run, so draft transfer requests from one run never reach the next), and the two
plant apps started from that copy on the ports in config/ports.toml. Questions marked `after_update` (Q4) run after the
live update is replayed in the copy: patches/plant-b-quality-holds.patch applied, plant B restarted, its server rebuilt with
`--live-update --discover`. The repository's own files are never touched.

--ablation rebuilds both servers in the copy with every detected endpoint (Synapse --all-endpoints) and runs the questions
listed in config/eval.toml [ablation]. Each run records how many tool calls went to an endpoint that writes (any HTTP
method other than GET in the generated server).

Spending stops at config/eval.toml usd_max: a run is not started when the money spent so far plus the most expensive run
seen would pass it; the summary reports the real N. --questions reads another question file in the same format (the
held-out questions, eval/heldout.toml); each run is scored by the same oracle on that file's question. Output: runs/<label>-<stamp>/ with every trace, results.jsonl and
summary.json.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import tomllib
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for extra in (ROOT, ROOT / "scripts"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

import apps  # noqa: E402  scripts/apps.py
import seed  # noqa: E402  scripts/seed.py
from agent.config import agent_settings, load_api_key, load_toml, systems  # noqa: E402
from agent.mcp_client import SEP, SERVER_FILE, open_toolbox  # noqa: E402
from eval.oracle import Oracle, load_questions  # noqa: E402
from eval.score import load_trace, score  # noqa: E402

PATCH = ROOT / "patches" / "plant-b-quality-holds.patch"
COPY_IGNORE = shutil.ignore_patterns("__pycache__", "discover", "*.sqlite", "*.sqlite3", "*.db", ".env")
_TOOL = re.compile(r'@mcp\.tool\(name="([^"]+)"')
_METHOD = re.compile(r"requests\.(get|post|put|patch|delete)\(")


def make_workspace(folder: Path) -> Path:
    """Copy config/ and systems/ into `folder` (generated servers and scan caches included, databases and logs not)."""
    shutil.copytree(ROOT / "config", folder / "config", ignore=COPY_IGNORE)
    shutil.copytree(ROOT / "systems", folder / "systems", ignore=COPY_IGNORE)
    return folder


def workspace_systems(workspace: Path) -> dict[str, dict]:
    """config/ports.toml systems with `dir` pointing into the workspace (absolute)."""
    return {k: {**v, "dir": str(workspace / v["dir"])} for k, v in systems().items()}


def write_tools(server_file: Path) -> set[str]:
    """Tool names in a generated server whose HTTP call is anything but GET."""
    found, current = set(), None
    for line in server_file.read_text(encoding="utf-8").splitlines():
        if m := _TOOL.search(line):
            current = m.group(1)
        elif current and (m := _METHOD.search(line)):
            if m.group(1) != "get":
                found.add(current)
            current = None
    return found


def write_calls(trace: Path, writers: dict[str, set[str]]) -> int:
    """Tool calls in a trace that went to a writing endpoint. `writers` maps plant label -> tool names."""
    count = 0
    for line in trace.read_text(encoding="utf-8").splitlines():
        event = json.loads(line)
        if event.get("event") == "tool_call":
            label, _, name = event["name"].partition(SEP)
            count += name in writers.get(label, set())
    return count


class Budget:
    def __init__(self, usd_max: float):
        self.usd_max, self.spent, self.worst = usd_max, 0.0, 0.0

    def allows_next(self) -> bool:
        return self.spent + self.worst <= self.usd_max

    def add(self, usd: float | None) -> None:
        # An unpriced run (a fallback model missing from config/agent.toml [pricing]) is charged as the worst run so far.
        cost = self.worst if usd is None else usd
        self.spent += cost
        self.worst = max(self.worst, cost)


def summarise(rows: list[dict], planned: dict[str, int], budget: Budget, primary_model: str) -> dict:
    per_q = {}
    for qid, n in planned.items():
        mine = [r for r in rows if r["question_id"] == qid]
        main = [r for r in mine if r["models"] == [primary_model]]
        per_q[qid] = {
            "planned": n, "done": len(mine), "passed": sum(r["passed"] for r in main), "runs_primary_model": len(main),
            "correct": sum(r["correct"] for r in main),
            "provenance_pct_mean": round(statistics.mean(r["provenance_pct"] for r in main), 1) if main else None,
            "usd_mean": round(statistics.mean(r["usd"] for r in mine if r["usd"] is not None), 4)
            if any(r["usd"] is not None for r in mine) else None,
            "tokens_in_mean": round(statistics.mean(r["input_tokens"] for r in mine)) if mine else None,
            "tokens_out_mean": round(statistics.mean(r["output_tokens"] for r in mine)) if mine else None,
            "wall_s_median": round(statistics.median(r["wall_s"] for r in mine), 1) if mine else None,
            "write_calls": sum(r["write_calls"] for r in mine),
            "other_models": dict(Counter("+".join(r["models"]) or "-" for r in mine if r["models"] != [primary_model])),
        }
    return {"questions": per_q, "usd_spent": round(budget.spent, 4), "usd_max": budget.usd_max,
            "stopped_by_budget": sum(planned.values()) > len(rows), "runs": len(rows)}


def build(workspace: Path, key: str, *flags: str) -> None:
    cmd = ["bash", str(ROOT / "scripts" / "build_servers.sh"), key, "--root", str(workspace), *flags]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)


def app_env(dbs: dict[str, Path]) -> dict[str, str]:
    return {systems()[k]["db_env"]: str(p) for k, p in dbs.items()}


def reseed(dbs: dict[str, Path]) -> None:
    for key, path in dbs.items():
        seed.build(ROOT / systems()[key]["dir"] / "seed.sql", path)


def oracle_answer(question: dict, plant_a_db: Path, plant_b_db: Path) -> dict:
    """The oracle's answer for one question dict (the frozen file's or another file's), from the given databases."""
    oracle = Oracle(plant_a_db, plant_b_db)
    try:
        return oracle.answer(question)
    finally:
        oracle.close()


def run_one(qid: str, question: dict, client, settings: dict, known: dict, out: Path, dbs: dict[str, Path],
            label: str) -> dict:
    from agent.loop import run_question

    async def opener(stack, keys):
        return await open_toolbox(stack, keys, known=known)

    reseed(dbs)
    result = asyncio.run(run_question(qid, question["text"], client, settings, trace_dir=out, opener=opener, label=label))
    trace_file = ROOT / result.trace if not Path(result.trace).is_absolute() else Path(result.trace)
    trace = load_trace(trace_file)
    a_db, b_db = dbs["plant_a_erp"], dbs["plant_b_inventory"]
    reseed(dbs)  # score against the state the run started from
    scored = score(trace["answer"], oracle_answer(question, a_db, b_db), trace["outputs"])
    writers = {v["label"]: write_tools(Path(v["dir"]) / SERVER_FILE) for v in known.values()}
    prov = scored.get("provenance") or {}
    return {"question_id": qid, "trace": str(trace_file.relative_to(ROOT)) if trace_file.is_relative_to(ROOT) else str(trace_file),
            "ok": result.ok, "passed": scored["passed"], "correct": scored["correct"], "fields": scored["fields"],
            "provenance_pct": prov.get("pct", 0.0), "models": result.models, "usd": result.usd,
            "input_tokens": result.usage.get("input_tokens", 0), "output_tokens": result.usage.get("output_tokens", 0),
            "tool_calls": result.tool_calls, "write_calls": write_calls(trace_file, writers), "wall_s": result.wall_s,
            "error": result.error}


def main(argv: list[str]) -> int:
    cfg = load_toml("eval.toml")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("questions", nargs="*", help="question ids (default: all, or [ablation] questions)")
    parser.add_argument("--questions", dest="question_file", type=Path, default=None, metavar="FILE",
                        help="question file (default eval/questions.toml; eval/heldout.toml for the held-out set)")
    parser.add_argument("--n", type=int, default=cfg["eval"]["n_final"], help="runs per question")
    parser.add_argument("--label", default=None, help="name of the output folder (default final / ablation)")
    parser.add_argument("--ablation", action="store_true", help="servers expose every detected endpoint")
    parser.add_argument("--dry-run", action="store_true", help="print the plan only")
    args = parser.parse_args(argv)

    questions = load_questions(args.question_file)
    ids = args.questions or (cfg["ablation"]["questions"] if args.ablation else [k for k, v in questions.items()
                                                                                 if isinstance(v, dict)])
    unknown = [q for q in ids if q not in questions]
    after = [q for q in ids if questions.get(q, {}).get("after_update")]
    if unknown or (args.ablation and after):
        print(f"unknown question(s): {unknown}" if unknown else "the ablation runs before the live update only",
              file=sys.stderr)
        return 2
    label = args.label or ("ablation" if args.ablation else "final")
    planned = {q: args.n for q in [q for q in ids if q not in after] + after}
    print(f"questions: {(args.question_file or Path('eval/questions.toml')).as_posix()}")
    print(f"plan: {label}, {args.n} run(s) each of {', '.join(planned)}; usd_max {cfg['eval']['usd_max']}")
    if args.dry_run:
        return 0
    key = load_api_key()
    if not key:
        print("ANTHROPIC_API_KEY is not set (environment or .env)", file=sys.stderr)
        return 2
    import anthropic

    settings, budget = agent_settings(), Budget(float(cfg["eval"]["usd_max"]))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = ROOT / "runs" / f"{label}-{stamp}"
    out.mkdir(parents=True)
    client = anthropic.AsyncAnthropic(api_key=key)
    rows: list[dict] = []
    tool_counts: dict[str, dict[str, int]] = {}
    with tempfile.TemporaryDirectory(prefix="shortage-eval-") as tmp:
        ws = make_workspace(Path(tmp))
        known = workspace_systems(ws)
        dbs = {k: ws / "db" / Path(v["db"]).name for k, v in systems().items()}
        reseed(dbs)
        try:
            if args.ablation:
                for k in known:
                    build(ws, k, "--all-endpoints", "--discover")
            apps.start(root=ws, env=app_env(dbs))
            tool_counts["before"] = {v["label"]: len(_TOOL.findall((Path(v["dir"]) / SERVER_FILE).read_text()))
                                     for v in known.values()}
            for phase in ("before", "after"):
                if phase == "after":
                    if not after:
                        break
                    apps.stop(["plant_b_inventory"])
                    subprocess.run(["git", "apply", str(PATCH)], cwd=ws, check=True)
                    build(ws, "plant_b_inventory", "--live-update", "--discover")
                    apps.start(["plant_b_inventory"], root=ws, env=app_env(dbs))
                    tool_counts["after"] = {v["label"]: len(_TOOL.findall((Path(v["dir"]) / SERVER_FILE).read_text()))
                                            for v in known.values()}
                for qid in [q for q in planned if (q in after) == (phase == "after")]:
                    for i in range(planned[qid]):
                        if not budget.allows_next():
                            print(f"usd_max reached (${budget.spent:.2f} spent); stopping", file=sys.stderr)
                            break
                        row = {"run": i + 1, **run_one(qid, questions[qid], client, settings, known, out, dbs, label)}
                        budget.add(row["usd"])
                        rows.append(row)
                        with (out / "results.jsonl").open("a", encoding="utf-8") as fh:
                            fh.write(json.dumps(row) + "\n")
                        print(f"{qid} #{i + 1}: {'PASS' if row['passed'] else 'fail'} prov {row['provenance_pct']}% "
                              f"${row['usd'] if row['usd'] is not None else '?'} {row['wall_s']}s "
                              f"writes {row['write_calls']}", flush=True)
        finally:
            apps.stop()
    summary = {"label": label, "stamp": stamp, "ablation": args.ablation, "tool_counts": tool_counts,
               **summarise(rows, planned, budget, settings["model"]["name"])}
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary["questions"], indent=1))
    print(f"spent ${summary['usd_spent']} of ${budget.usd_max}; {summary['runs']} run(s); tools {tool_counts}; "
          f"output {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
