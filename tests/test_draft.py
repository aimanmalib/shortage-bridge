"""The recorded draft transfer request run (PRD §9, config/eval.toml [draft]): one write call, status draft, and the
release endpoint is never a tool. No network, no model."""
from __future__ import annotations

import json
import shutil
import tomllib

import pytest

from plant_b_fixture import ROOT
from eval import draft


def cfg() -> dict:
    return tomllib.loads((ROOT / "config" / "eval.toml").read_text(encoding="utf-8"))["draft"]


def test_recorded_draft_run_makes_one_draft_and_passes_its_oracle():
    rec = draft.record()
    assert rec is not None
    assert rec["passed"] and rec["provenance_pct"] == 100.0
    assert rec["write_calls"] == len(rec["requests"]) >= 1
    assert all(r["created"]["status"] == "draft" and not r["created"]["released_by"] for r in rec["requests"])
    released = {n["endpoint"] for n in rec["not_exposed"]}
    assert "POST /transfer-requests/{id}/release" in released


def _copy(tmp_path, mutate) -> tuple:
    """A copy of the repo parts eval.draft reads, with the trace changed by `mutate(events)`."""
    for part in ("systems", "config"):
        shutil.copytree(ROOT / part, tmp_path / part, ignore=shutil.ignore_patterns("*.sqlite", "__pycache__"))
    c = cfg()
    src = ROOT / c["trace"]
    events = [json.loads(l) for l in src.read_text(encoding="utf-8").splitlines() if l.strip()]
    mutate(events)
    dst = tmp_path / c["trace"]
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
    return tmp_path, c


def test_sabotage_released_request_is_rejected(tmp_path):
    def release(events):
        for e in events:
            if e.get("event") == "tool_call" and e["name"].endswith("create_transfer_request"):
                body = json.loads(e["output"][e["output"].index("{"):])
                body |= {"status": "released", "released_at": "2026-12-07T15:00:00+08:00"}
                e["output"] = json.dumps(body)
    root, c = _copy(tmp_path, release)
    with pytest.raises(SystemExit, match="not in draft status"):
        draft.record(root, c)


def test_sabotage_other_question_is_rejected(tmp_path):
    root, c = _copy(tmp_path, lambda events: None)
    with pytest.raises(SystemExit, match="differs"):
        draft.record(root, c | {"question": "Something else"})


def test_no_trace_means_no_draft_section():
    assert draft.record(cfg=cfg() | {"trace": ""}) is None


def test_viewer_and_results_quote_the_same_record():
    rec = draft.record()
    index = json.loads((ROOT / "viewer" / "data" / "index.json").read_text(encoding="utf-8"))
    assert index["draft"]["write_calls"] == rec["write_calls"]
    assert index["draft"]["requests"][0]["qty_ea"] == rec["requests"][0]["created"]["qty_ea"]
    results = (ROOT / "eval" / "results.md").read_text(encoding="utf-8")
    assert "## Draft transfer request" in results and rec["trace"] in results
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "never asked for a draft" not in readme
