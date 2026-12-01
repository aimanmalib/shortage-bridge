"""Replay without a key (PRD §4.6, J5): a recorded trace whose tools answer the same passes; one changed result fails.

No app, server, network or model here: the tool caller is a fake that answers from a frozen fixture trace.
"""
from __future__ import annotations

import asyncio
import copy
import json
from pathlib import Path

import pytest

from eval import replay
from eval.score import load_trace, score
from test_score import EVIDENCE, EXPECTED, OUTPUTS

ROOT = Path(__file__).resolve().parents[1]
NAMES = {"c_wo": ("A__get_work_order_shortages", {"wo_id": "WO-1"}), "c_xref": ("A__get_cross_references", {"part_no": "P-1"}),
         "c_stock": ("B__get_item_stock", {"code": "KB-1"}), "c_res": ("B__get_item_reservations", {"code": "KB-1"}),
         "c_cut": ("B__get_shipping_cutoffs", {}), "c_lane": ("A__list_transport_lanes", {})}


@pytest.fixture()
def trace(tmp_path) -> Path:
    """A frozen trace in the shape agent/loop.py writes: start, tools_list, tool calls, final answer, end."""
    answer = copy.deepcopy(EXPECTED)
    answer["evidence"] = [{"field": f, "tool_call_id": i} for f, i in EVIDENCE]
    events = [{"event": "start", "question_id": "Q1"}, {"event": "tools_list", "servers": []}]
    events += [{"event": "tool_call", "id": cid, "name": NAMES[cid][0], "input": NAMES[cid][1], "output": out,
                "is_error": False} for cid, out in OUTPUTS.items()]
    events += [{"event": "final_answer", "answer": answer}, {"event": "end", "ok": True}]
    path = tmp_path / "ask-Q1-fixture.jsonl"
    path.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
    return path


def fake_tools(change: dict[str, str] | None = None, error: str | None = None):
    """A caller that answers like the recorded servers; `change` swaps one result, `error` flips one is_error."""
    by_call = {(name, json.dumps(args, sort_keys=True)): cid for cid, (name, args) in NAMES.items()}

    async def caller(name: str, args: dict) -> tuple[str, bool]:
        cid = by_call[(name, json.dumps(args, sort_keys=True))]
        return (change or {}).get(cid, OUTPUTS[cid]), cid == error
    return caller


def run(trace: Path, caller) -> tuple[int, list[str]]:
    calls = replay.recorded_calls(replay.read_events(trace))
    replayed = asyncio.run(replay.replay_calls(calls, caller))
    scored = score(load_trace(trace)["answer"], EXPECTED, {r.call.id: r.output for r in replayed})
    return replay.report(trace, replayed, scored)


def test_identical_results_and_oracle_pass_give_zero(trace):
    code, lines = run(trace, fake_tools())
    assert code == 0
    assert lines[-1].startswith(f"{len(OUTPUTS)}/{len(OUTPUTS)} tool results identical · oracle PASS")
    assert all("DIFFERENT" not in line for line in lines)


def test_one_changed_result_fails_and_shows_the_difference(trace):
    # Sabotage: plant B now reports 14 boxes in lot L-1 instead of 15.
    changed = OUTPUTS["c_stock"].replace('"qtyBoxes": 15', '"qtyBoxes": 14')
    assert changed != OUTPUTS["c_stock"]
    code, lines = run(trace, fake_tools(change={"c_stock": changed}))
    assert code == 1
    assert lines[-1].startswith(f"{len(OUTPUTS) - 1}/{len(OUTPUTS)} tool results identical")
    text = "\n".join(lines)
    assert "B__get_item_stock" in text and "DIFFERENT" in text
    assert '-' in text and '"qtyBoxes": 14' in text  # the diff names the new value


def test_a_flipped_error_flag_is_a_difference(trace):
    code, lines = run(trace, fake_tools(error="c_cut"))
    assert code == 1
    assert any("is_error recorded False, now True" in line for line in lines)


def test_identical_results_with_a_failing_answer_still_fail(trace, tmp_path):
    events = replay.read_events(trace)
    for event in events:
        if event["event"] == "final_answer":
            event["answer"]["usable_qty_ea"] = 288
    wrong = tmp_path / "wrong.jsonl"
    wrong.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
    code, lines = run(wrong, fake_tools())
    assert code == 1
    assert "oracle FAIL" in lines[-1] and "usable_qty_ea" in lines[-2]


def test_quiet_prints_only_differences_and_summary(trace):
    calls = replay.recorded_calls(replay.read_events(trace))
    replayed = asyncio.run(replay.replay_calls(calls, fake_tools()))
    _, lines = replay.report(trace, replayed, {"passed": True, "correct": True, "provenance": {"pct": 100.0}}, quiet=True)
    assert len(lines) == 2


def test_default_trace_is_the_run_the_viewer_opens_first():
    path = replay.default_trace()
    index = json.loads(replay.VIEWER_INDEX.read_text(encoding="utf-8"))
    assert path.is_file() and path.is_relative_to(ROOT / "runs")
    assert load_trace(path)["question_id"] == index["default_question"]


def test_cannot_replay_a_question_after_the_live_update_or_a_missing_trace(tmp_path, capsys):
    after = tmp_path / "ask-Q4.jsonl"
    after.write_text(json.dumps({"event": "start", "question_id": "Q4"}) + "\n", encoding="utf-8")
    assert replay.main([str(after)]) == 2
    assert "live update" in capsys.readouterr().err
    assert replay.main([str(tmp_path / "none.jsonl")]) == 2


def test_run_sh_replays_before_asking_for_a_key():
    text = (ROOT / "demo" / "run.sh").read_text(encoding="utf-8")
    assert text.index("eval.replay") < text.index("load_api_key")
