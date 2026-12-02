"""Copy recorded runs into viewer/data/ for the static viewer (PRD §4.7).

Reads config/viewer.toml. Writes:
- viewer/data/index.json   questions, every run's pass/fail, live-update tool lists, summary figures
- viewer/data/runs/<Qn>-<k>.json   one trace each: tool calls (outputs cut to max_output_chars), final answer,
  per-field check against the oracle, untraced values

The oracle answer is computed again here from fresh seed databases (eval.oracle), and each run is scored again with
eval.score, so the viewer shows the same verdict as eval/results.md. No network, no model call.

Usage: python -m scripts.build_viewer_data [--check]
--check exits 1 when the files on disk differ from what would be written (stale viewer data).
"""
from __future__ import annotations

import argparse
import json
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eval.draft import record as draft_record  # noqa: E402
from eval.oracle import expected as oracle_expected, load_questions  # noqa: E402
from eval.score import score  # noqa: E402

FIELDS = ("plant_b_code", "usable_qty_ea", "lots", "bins", "eta", "excluded", "covered_work_orders")


def load_config(path: Path | None = None) -> dict:
    return tomllib.loads((path or ROOT / "config" / "viewer.toml").read_text(encoding="utf-8"))


def newest(prefix: str, runs: Path) -> Path:
    found = sorted(p for p in runs.glob(prefix + "*") if p.is_dir())
    if not found:
        raise SystemExit(f"no run folder {prefix}* under {runs}")
    return found[-1]


def read_events(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def cut(text: str, limit: int) -> tuple[str, bool]:
    return (text, False) if len(text) <= limit else (text[:limit], True)


def trace_view(path: Path, limit: int) -> dict:
    """The parts of one trace the viewer shows. Thinking blocks and signatures are dropped."""
    events = read_events(path)
    start = next((e for e in events if e.get("event") == "start"), {})
    end = next((e for e in events if e.get("event") == "end"), {})
    answers = [e for e in events if e.get("event") == "final_answer"]
    calls, notes = [], {}
    t0 = start.get("ts")
    for e in events:
        if e.get("event") == "response":
            texts = [c.get("text", "") for c in e.get("content", []) if c.get("type") == "text" and c.get("text")]
            if texts:
                notes[e.get("turn")] = " ".join(texts)
        if e.get("event") == "tool_call":
            output, cut_flag = cut(str(e.get("output", "")), limit)
            name = e.get("name", "")
            calls.append({"id": e.get("id"), "turn": e.get("turn"), "system": e.get("system"),
                          "tool": name.split("__", 1)[-1], "input": e.get("input", {}), "output": output,
                          "cut": cut_flag, "ms": e.get("ms"), "error": bool(e.get("is_error"))})
    tools = next((e.get("servers", []) for e in events if e.get("event") == "tools_list"), [])
    return {"question_id": start.get("question_id"), "question": start.get("question"), "started": t0,
            "model": (start.get("model") or {}).get("name"), "tools": {s.get("label"): s.get("tools", []) for s in tools},
            "calls": calls, "notes": {str(k): v for k, v in notes.items()},
            "answer": answers[-1]["answer"] if answers and end.get("ok") else None,
            "end": {k: end.get(k) for k in ("ok", "error", "models", "usage", "usd", "tool_calls", "wall_s")}}


def outputs_of(path: Path) -> dict[str, str]:
    return {e["id"]: e.get("output", "") for e in read_events(path) if e.get("event") == "tool_call"}


def tool_names(path: Path) -> list[str]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return sorted(t["name"] for t in data.get("tools", []))


def server_path(path: Path) -> str:
    return json.loads(path.read_text(encoding="utf-8")).get("server", "")


DRAFT_KEYS = ("part_no", "rev", "qty_ea", "wo_id", "needed_by", "source_ref", "status", "released_by")


def draft_view(rec: dict | None) -> dict | None:
    """The draft transfer request run (eval/draft.py) as the viewer shows it: verdict, counts, each request's fields."""
    if rec is None:
        return None
    return {k: rec[k] for k in ("trace", "question", "scored_as", "passed", "tool_calls", "write_calls", "tool",
                                "not_exposed")} | {
        "requests": [{"id": r["created"].get("id"), "system": r["system"],
                      **{k: r["created"].get(k) for k in DRAFT_KEYS}} for r in rec["requests"]]}


def build(cfg: dict, root: Path = ROOT) -> dict[str, object]:
    """Return {relative path under viewer/data: JSON value}."""
    runs = root / "runs"
    src = cfg["sources"]
    final = root / "runs" / src["final"] if src.get("final") else newest(src["final_prefix"], runs)
    rows = [json.loads(l) for l in (final / "results.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    summary = json.loads((final / "summary.json").read_text(encoding="utf-8"))
    questions = load_questions()
    limit = int(cfg["trace"]["max_output_chars"])
    expected = {q: oracle_expected(q) for q in sorted({r["question_id"] for r in rows})}

    files: dict[str, object] = {}
    by_q: dict[str, list[dict]] = {}
    for row in rows:
        q = row["question_id"]
        trace_path = root / row["trace"]
        view = trace_view(trace_path, limit)
        verdict = score(view["answer"], expected[q], outputs_of(trace_path))
        if verdict["passed"] != row["passed"]:
            raise SystemExit(f"{row['trace']}: viewer verdict {verdict['passed']} differs from results.jsonl {row['passed']}")
        k = len(by_q.setdefault(q, [])) + 1
        name = f"runs/{q}-{k}.json"
        view.update({"run": k, "trace": row["trace"], "expected": expected[q], "fields": verdict["fields"],
                     "passed": verdict["passed"], "provenance": verdict["provenance"]})
        files[name] = view
        by_q[q].append({"run": k, "file": name, "passed": row["passed"], "provenance_pct": row["provenance_pct"],
                        "tool_calls": row["tool_calls"], "wall_s": row["wall_s"], "usd": row["usd"]})

    def first_pass(q: str) -> int:
        return next((r["run"] for r in by_q[q] if r["passed"]), 1)

    default_run = int(cfg["trace"]["default_run"])
    before_q, after_q = src["before_question"], src["after_question"]
    index = {
        "final_folder": final.relative_to(root).as_posix(),
        "model": next((r["models"][0] for r in rows if r.get("models")), None),
        "questions_version": questions.get("version"),
        "questions": [{"id": q, "text": questions[q]["text"], "now": questions[q]["now"],
                       "runs": by_q[q], "default_run": default_run or first_pass(q),
                       "summary": summary["questions"].get(q, {})} for q in by_q],
        "default_question": cfg["trace"]["default_question"],
        "live_update": {
            "tools_a": tool_names(root / src["tools_plant_a"]),
            "tools_b_before": tool_names(root / src["tools_before"]),
            "tools_b_after": tool_names(root / src["tools_after"]),
            "same_server_path": server_path(root / src["tools_before"]) == server_path(root / src["tools_after"]),
            "before": {"question": before_q, "file": f"runs/{before_q}-{first_pass(before_q)}.json"},
            "after": {"question": after_q, "file": f"runs/{after_q}-{first_pass(after_q)}.json"},
        },
        "totals": {"runs": len(rows), "passed": sum(r["passed"] for r in rows),
                   "write_calls": sum(r.get("write_calls", 0) for r in rows),
                   "usd": round(sum(r.get("usd") or 0 for r in rows), 2)},
        "replay": cfg["replay"],
        "links": cfg["links"],
        "fields": list(FIELDS),
        "draft": draft_view(draft_record(root)),
    }
    files["index.json"] = index
    return files


def render(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, indent=1, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="exit 1 when viewer/data is stale")
    ap.add_argument("--out", type=Path, default=ROOT / "viewer" / "data")
    args = ap.parse_args(argv)
    files = build(load_config())
    stale = []
    for rel, value in files.items():
        path = args.out / rel
        text = render(value)
        if args.check:
            if not path.exists() or path.read_text(encoding="utf-8") != text:
                stale.append(rel)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    if args.check:
        extra = [p.relative_to(args.out).as_posix() for p in args.out.rglob("*.json")
                 if p.relative_to(args.out).as_posix() not in files]
        if stale or extra:
            print("viewer data is stale:", ", ".join(stale + extra))
            return 1
        print(f"viewer data is up to date ({len(files)} files)")
        return 0
    print(f"wrote {len(files)} files to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
