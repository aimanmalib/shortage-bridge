"""Scoring (PRD §3.1-3.2, §6 K6): a correct, fully cited answer passes; one wrong field or one untraced value fails."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from eval.score import load_trace, provenance, score

ROOT = Path(__file__).resolve().parents[1]

# A small fixed scenario in the shape the generated tools return (frozen test data, not the seed).
OUTPUTS = {
    "c_wo": json.dumps({"work_order": {"wo_id": "WO-1"}, "shortages": [{"part_no": "P-1", "short_ea": 300}]}),
    "c_xref": json.dumps({"part_no": "P-1", "external_code": "KB-1", "ea_per_external": 12, "rev_format": "REV-{rev}"}),
    "c_stock": json.dumps({"itemCode": "KB-1", "boxQty": 12, "lots": [
        {"lotNo": "L-1", "rev": "REV-C", "qtyBoxes": 15, "rackBin": "R1", "dock": "MAIN"},
        {"lotNo": "L-2", "rev": "REV-C", "qtyBoxes": 13, "rackBin": "R2", "dock": "MAIN"},
        {"lotNo": "L-9", "rev": "REV-A", "qtyBoxes": 4, "rackBin": "R9", "dock": "MAIN"}]}),
    "c_res": json.dumps({"itemCode": "KB-1", "reservations": [{"resNo": "RS-1", "lotNo": "L-2", "qtyBoxes": 3}]}),
    "c_cut": json.dumps({"cutoffs": [{"dock": "MAIN", "cutoffLocal": "16:00", "utcOffset": "+08:00"}]}),
    "c_lane": json.dumps({"lane_id": "LN-1", "transit_minutes": 540}) + "\n" + json.dumps({"lane_id": "LN-2", "transit_minutes": 600}),
}
EXPECTED = {"plant_b_code": "KB-1", "usable_qty_ea": 300, "lots": ["L-1", "L-2"], "bins": ["R1", "R2"],
            "eta": "2026-12-08T01:00:00+08:00", "excluded": [{"lot": "L-9", "reason": "revision"}],
            "covered_work_orders": ["WO-1"]}
EVIDENCE = [("plant_b_code", "c_xref"), ("usable_qty_ea", "c_stock"), ("usable_qty_ea", "c_res"), ("lots[0]", "c_stock"),
            ("lots[1]", "c_stock"), ("bins", "c_stock"), ("eta", "c_cut"), ("eta", "c_lane"), ("excluded[0]", "c_stock"),
            ("covered_work_orders[0]", "c_wo")]


@pytest.fixture()
def answer():
    out = copy.deepcopy(EXPECTED)
    out["lots"].reverse()  # order does not matter
    out["bins"].reverse()
    out["excluded"][0]["reason"] = "rev A cannot replace rev C"  # reasons are free text
    out["evidence"] = [{"field": f, "tool_call_id": i} for f, i in EVIDENCE]
    out["narrative"] = "Yes."
    return out


def test_correct_and_fully_cited_answer_passes(answer):
    result = score(answer, EXPECTED, OUTPUTS)
    assert result["passed"] and result["correct"]
    assert result["provenance"] == {"atoms": 9, "traced": 9, "pct": 100.0, "untraced": []}


def test_box_conversion_and_cutoff_plus_transit_are_traced(answer):
    # 300 appears nowhere literally in the cited outputs: 12 x (15 + 13 - 3); ETA = 16:00 cutoff + 540 min.
    assert "300" not in OUTPUTS["c_stock"] + OUTPUTS["c_res"]
    assert "2026-12-08" not in OUTPUTS["c_cut"] + OUTPUTS["c_lane"]
    assert provenance(answer, OUTPUTS)["untraced"] == []


@pytest.mark.parametrize("field, value", [("usable_qty_ea", 288), ("lots", ["L-1"]), ("eta", "2026-12-08T02:00:00+08:00"),
                                          ("excluded", []), ("covered_work_orders", []), ("plant_b_code", "KB-2")])
def test_one_wrong_field_fails(answer, field, value):
    answer[field] = value
    result = score(answer, EXPECTED, OUTPUTS)
    assert not result["passed"] and result["fields"][field] is False


def test_number_without_citation_fails(answer):
    answer["evidence"] = [e for e in answer["evidence"] if e["field"] != "usable_qty_ea"]
    result = score(answer, EXPECTED, OUTPUTS)
    assert result["correct"] and not result["passed"] and result["provenance"]["untraced"] == ["usable_qty_ea"]


def test_citing_a_call_that_does_not_hold_the_value_fails(answer):
    for item in answer["evidence"]:
        if item["field"] == "lots[1]":
            item["tool_call_id"] = "c_cut"
    assert provenance(answer, OUTPUTS)["untraced"] == ["lots[1]"]


def test_quantity_not_derivable_from_cited_lots_fails(answer):
    expected = dict(EXPECTED, usable_qty_ea=336)  # 12 x 28 ignores the reservation
    answer["usable_qty_ea"] = 336
    result = score(answer, expected, OUTPUTS)
    assert result["correct"] and result["provenance"]["untraced"] == ["usable_qty_ea"]


def test_eta_not_matching_a_cited_cutoff_fails(answer):
    answer["eta"] = "2026-12-08T03:00:00+08:00"
    assert "eta" in provenance(answer, OUTPUTS)["untraced"]


def test_no_final_answer_fails():
    assert score(None, EXPECTED, OUTPUTS)["passed"] is False


def test_recorded_q1_runs_score_as_documented():
    from eval.oracle import expected

    want = expected("Q1")
    first = load_trace(ROOT / "runs" / "ask-Q1-20261130T120103208642Z.jsonl")
    second = load_trace(ROOT / "runs" / "ask-Q1-20261130T120224983769Z.jsonl")
    assert first["question_id"] == "Q1" and score(first["answer"], want, first["outputs"])["provenance"]["pct"] == 0.0
    result = score(second["answer"], want, second["outputs"])
    assert result["passed"], result
