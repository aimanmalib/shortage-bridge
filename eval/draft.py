"""The one recorded run that asks for a draft transfer request (PRD §9; config/eval.toml [draft]).

The scored evaluation never asks for a draft, so its runs make no write calls. This run asks the Q1 scenario and then
for a draft. Its answer is scored with the oracle of `scored_as`, and its write calls are counted the same way the
evaluation counts them (eval.run_eval.write_tools). eval/report.py and scripts/build_viewer_data.py both read it from
here, so results.md, the README and the viewer quote the same record. No network, no model call.

Usage: python -m eval.draft   prints the record as JSON
"""
from __future__ import annotations

import json
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.config import load_toml, systems  # noqa: E402
from eval.oracle import expected  # noqa: E402
from eval.run_eval import SERVER_FILE, write_tools  # noqa: E402
from eval.score import load_trace, score  # noqa: E402


def settings() -> dict:
    return load_toml("eval.toml").get("draft", {})


def endpoints() -> dict:
    return tomllib.loads((ROOT / "config" / "endpoints.toml").read_text(encoding="utf-8"))


def _json(text: str) -> dict:
    """The JSON object in a tool output (a `tool_call_id:` line may come first)."""
    return json.loads(text[text.index("{"):])


def record(root: Path = ROOT, cfg: dict | None = None) -> dict | None:
    """The draft run as the report and the viewer show it; None when config/eval.toml has no [draft] trace.

    Raises SystemExit when the trace is not what the config says: another question, no draft call, a request that is
    not in draft status, or a write call to anything but the draft tool."""
    cfg = settings() if cfg is None else cfg
    if not cfg.get("trace"):
        return None
    path = root / cfg["trace"]
    events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    start = next((e for e in events if e.get("event") == "start"), {})
    if start.get("question") != cfg["question"]:
        raise SystemExit(f"{cfg['trace']}: the recorded question differs from config/eval.toml [draft] question")
    known = systems()
    writers = {v["label"]: write_tools(root / v["dir"] / SERVER_FILE) for v in known.values()}
    calls = [e for e in events if e.get("event") == "tool_call"]
    writes = [e for e in calls if e.get("name", "").split("__", 1)[-1] in writers.get(e.get("system"), set())]
    drafts = [e for e in writes if e["name"].split("__", 1)[-1] == cfg["tool"] and not e.get("is_error")]
    if len(drafts) != len(writes) or not drafts:
        raise SystemExit(f"{cfg['trace']}: expected only {cfg['tool']} write calls, found "
                         f"{[e.get('name') for e in writes]}")
    made = [_json(str(e.get("output", ""))) for e in drafts]
    if any(m.get("status") != "draft" or m.get("released_at") for m in made):
        raise SystemExit(f"{cfg['trace']}: a transfer request is not in draft status")
    trace = load_trace(path)
    verdict = score(trace["answer"], expected(cfg["scored_as"]), trace["outputs"])
    ep = endpoints()
    return {
        "trace": cfg["trace"], "question": cfg["question"], "scored_as": cfg["scored_as"],
        "passed": verdict["passed"], "provenance_pct": (verdict.get("provenance") or {}).get("pct", 0.0),
        "tool_calls": len(calls), "write_calls": len(writes), "tool": cfg["tool"],
        "requests": [{"call_id": e.get("id"), "system": e.get("system"), "input": e.get("input", {}), "created": m}
                     for e, m in zip(drafts, made)],
        "usd": trace["end"].get("usd"), "wall_s": trace["end"].get("wall_s"),
        "not_exposed": [{"system": known[k]["label"], "endpoint": n} for k, v in ep.items()
                        if isinstance(v, dict) and k in known for n in v.get("not_exposed", [])],
    }


if __name__ == "__main__":
    print(json.dumps(record(), indent=2, default=str))
