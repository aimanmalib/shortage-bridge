"""Replay without a key (PRD §4.6, J5): a recorded trace whose tools answer the same passes; one changed result fails.
A question asked after the live update (Q4) replays against the patch and the server Synapse wrote for it (D41).

No app, server, network or model here: the tool caller is a fake that answers from a frozen fixture trace.
"""
from __future__ import annotations

import asyncio
import copy
import hashlib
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


def write_start(path: Path, question_id: str) -> Path:
    path.write_text(json.dumps({"event": "start", "question_id": question_id}) + "\n", encoding="utf-8")
    return path


def test_a_missing_trace_or_an_unknown_question_cannot_be_replayed(tmp_path, capsys):
    assert replay.main([str(tmp_path / "none.jsonl")]) == 2
    assert replay.main([str(write_start(tmp_path / "ask-Z9.jsonl", "Z9"))]) == 2
    assert "'Z9' is not in eval/questions.toml, eval/heldout.toml" in capsys.readouterr().err


def test_an_update_without_a_recorded_server_cannot_be_replayed(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(replay.live_updates, "load", lambda: {"quality-holds": {"ask": "Q4", "recorded_server": None}})
    assert replay.main([str(write_start(tmp_path / "ask-Q4.jsonl", "Q4"))]) == 2
    assert "no recorded server" in capsys.readouterr().err
    assert replay.main(["--live-update"]) == 2
    assert replay.main(["--live-update", "inbound"]) == 2


def test_questions_come_from_the_frozen_and_the_held_out_file_and_q4_pairs_with_q1():
    questions = replay.all_questions()
    assert {"Q1", "Q2", "Q3", "Q4", "H1", "H2", "H3", "H4"} <= set(questions)
    assert replay.question_before("Q4", questions) == "Q1"
    assert replay.update_for("Q4")[0] == "quality-holds" and replay.update_for("Q1") is None


def test_a_question_id_picks_that_questions_default_run():
    assert load_trace(replay.default_trace(question_id="Q4"))["question_id"] == "Q4"
    with pytest.raises(KeyError):
        replay.default_trace(question_id="H1")  # the viewer shows the frozen four


def test_recorded_update_server_is_the_file_every_recorded_q4_run_used():
    """The server kept for the replay was written by Synapse: its SHA-256 is the one each Q4 trace wrote down when the
    run was made, and the one in the tools list recorded after `synapse build --discover`."""
    _, update = replay.update_for("Q4")
    digest = hashlib.sha256((ROOT / update["recorded_server"]).read_bytes()).hexdigest()
    listed = json.loads((ROOT / "runs" / "tools-B-after.json").read_text(encoding="utf-8"))
    assert listed["server_sha256"] == digest
    traces = sorted((ROOT / "runs").rglob("ask-Q4-*.jsonl"))
    assert len(traces) >= 10
    for trace in traces:
        servers = {s["system"]: s for s in replay.recorded_servers(replay.read_events(trace))}
        assert servers[update["system"]]["server_sha256"] == digest, trace.name


def test_recorded_update_server_exposes_the_configured_endpoints_and_nothing_dangerous():
    from test_servers import ENDPOINTS, dangerous, tool_urls

    _, update = replay.update_for("Q4")
    text = (ROOT / update["recorded_server"]).read_text(encoding="utf-8")
    wanted = ENDPOINTS[update["system"]]["exposed"] + update["endpoints"]
    assert "Generated by Synapse" in text
    assert sorted(tool_urls(text)) == sorted(tuple(e.split(" ", 1)) for e in wanted)
    assert dangerous(text) == []


def test_prepare_update_patches_the_copy_and_puts_the_recorded_server_at_the_usual_path(tmp_path):
    from eval.run_eval import make_workspace

    ws = make_workspace(tmp_path / "ws")
    _, update = replay.update_for("Q4")
    route = update["endpoints"][0].split(" ", 1)[1]
    app, source = ws / "systems" / "plant-b-inventory" / "app.py", ROOT / "systems" / "plant-b-inventory" / "app.py"
    assert route not in app.read_text(encoding="utf-8")
    server = replay.prepare_update(ws, update)
    assert route in app.read_text(encoding="utf-8")
    assert server == ws / "systems" / "plant-b-inventory" / replay.SERVER_FILE
    assert server.read_bytes() == (ROOT / update["recorded_server"]).read_bytes()
    assert route not in source.read_text(encoding="utf-8")  # the repository's plant B is not touched


def test_change_lines_name_the_new_tool_and_the_changed_answer():
    def outcome(qid, qty, lots, excluded, tools):
        return replay.Outcome(0, qid, {"usable_qty_ea": qty, "lots": lots, "excluded": excluded},
                              [{"system": "plant_b_inventory", "label": "B", "tools": tools}], [{"server": "s.py"}], "abc")

    lines = replay.change_lines(outcome("Q1", 360, ["L-1", "L-2"], [], ["get_item_stock"]),
                                outcome("Q4", 180, ["L-2"], [{"lot": "L-1", "reason": "on hold"}],
                                        ["get_item_quality_holds", "get_item_stock"]))
    assert "plant B: 1 tool(s) before, 2 after; new: get_item_quality_holds" in lines
    assert "  usable_qty_ea: 360 -> 180" in lines and '  lots: ["L-1", "L-2"] -> ["L-2"]' in lines
    assert "  left out after the update: L-1 (on hold)" in lines
    assert any("the same paths" in line and "hash: the same" in line for line in lines)


def test_run_sh_replays_before_asking_for_a_key():
    text = (ROOT / "demo" / "run.sh").read_text(encoding="utf-8")
    assert text.index("eval.replay") < text.index("load_api_key")


def test_live_update_sh_replays_before_asking_for_synapse_or_a_key():
    text = (ROOT / "demo" / "live_update.sh").read_text(encoding="utf-8")
    assert text.index("eval.replay --live-update") < text.index("need_synapse")
