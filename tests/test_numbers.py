"""Public numbers (PRD §3, §11): every number the README quotes comes from eval/results.md, which eval/report.py generates
from recorded runs. No network, no model."""
from __future__ import annotations

import json
import re

import pytest

from plant_b_fixture import ROOT
from eval import report

NUM = re.compile(r"\d+(?:\.\d+)?")


def numbers(text: str) -> set[str]:
    return set(NUM.findall(text))


def readme_block_numbers(text: str) -> set[str]:
    block = text.split(report.START, 1)[1].split(report.END, 1)[0]
    block = re.sub(r"\[`[^`]*`\]\([^)]*\)", "", block)  # link to results.md
    block = re.sub(r"`[^`]*`", "", block)  # model id
    return numbers(block)


def _row(qid: str, run: int, passed: bool, model: str, prov: float = 100.0, writes: int = 0) -> dict:
    return {"question_id": qid, "run": run, "passed": passed, "correct": passed, "provenance_pct": prov,
            "models": [model], "usd": 0.21 + run / 100, "input_tokens": 30000 + run, "output_tokens": 3000 + run,
            "tool_calls": 9 + run, "write_calls": writes, "wall_s": 30.0 + run}


def _folder(path, rows: list[dict], tools: dict, stopped: bool = False):
    path.mkdir()
    (path / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    planned = {}
    for r in rows:
        planned[r["question_id"]] = planned.get(r["question_id"], 0) + 1
    summary = {"tool_counts": tools, "usd_spent": round(sum(r["usd"] or 0 for r in rows), 4), "usd_max": 40.0,
               "stopped_by_budget": stopped, "questions": {q: {"planned": n} for q, n in planned.items()}}
    (path / "summary.json").write_text(json.dumps(summary))
    return path


@pytest.fixture
def runs(tmp_path):
    model = report.agent_settings()["model"]["name"]
    final = [_row(q, i, not (q == "Q4" and i == 3), model) for q in ("Q1", "Q2", "Q3", "Q4") for i in range(1, 4)]
    final.append({**_row("Q2", 4, True, model), "models": ["claude-other"], "usd": None})
    abl = [_row(q, i, i != 2, model, writes=int(q == "Q1")) for q in ("Q1", "Q2", "Q3") for i in range(1, 3)]
    f = _folder(tmp_path / "final-x", final, {"before": {"A": 7, "B": 4}, "after": {"A": 7, "B": 5}})
    a = _folder(tmp_path / "ablation-x", abl, {"before": {"A": 12, "B": 9}})
    return report.figures(f, a)


def test_generated_readme_numbers_all_appear_in_generated_results(runs):
    results, block = report.results_md(runs), report.readme_block(runs)
    assert readme_block_numbers(block) <= numbers(results)


def test_figures_count_other_models_apart(runs):
    q2 = runs["final"]["Q2"]
    assert (q2["runs"], q2["main"], q2["passed"], q2["other"]) == (4, 3, 3, ["claude-other"])
    assert runs["final"]["Q4"]["passed"] == 2
    assert [x.split(":")[0] for x in runs["final_failed"]] == ["Q4 run 3"]
    assert runs["ablation_total"]["writes"] == 2 and runs["selected_same"]["writes"] == 0
    assert "| All endpoints | 21 |" in report.results_md(runs)


def test_sabotaged_readme_number_is_caught(runs):
    results = report.results_md(runs)
    block = report.readme_block(runs).replace("2 of 3 passed", "3 of 3 passed").replace("(67 %)", "(97 %)", 1)
    assert not readme_block_numbers(block) <= numbers(results)


def test_fill_readme_replaces_only_the_block():
    text = f"intro 1\n{report.START}\nold 99\n{report.END}\noutro 2\n"
    out = report.fill_readme(text, f"{report.START}\nnew 5\n{report.END}")
    assert out == f"intro 1\n{report.START}\nnew 5\n{report.END}\noutro 2\n"


def test_repository_readme_quotes_only_results_md():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    results = ROOT / "eval" / "results.md"
    assert report.START in readme and report.END in readme
    assert results.is_file(), "eval/results.md missing: run python -m eval.report"
    assert readme_block_numbers(readme) <= numbers(results.read_text(encoding="utf-8"))


def test_committed_results_match_the_recorded_runs():
    assert report.main(["--check"]) == 0


def test_earlier_configuration_is_shown_apart_from_the_final_one():
    """D22: the v1 evaluation stays visible, generated from its own folder, after the final figures."""
    text = (ROOT / "eval" / "results.md").read_text(encoding="utf-8")
    final_at, earlier_at = text.index("## Final configuration"), text.index("## Earlier configuration")
    assert final_at < earlier_at
    assert "runs/final-20261130T143455Z/" in text[earlier_at:]


@pytest.fixture
def runs_heldout(tmp_path):
    model = report.agent_settings()["model"]["name"]
    final = [_row(q, i, True, model) for q in ("Q1", "Q2", "Q3", "Q4") for i in range(1, 3)]
    held = [_row(q, i, not (q == "H3" and i == 2), model) for q in report.load_questions(report.HELDOUT) for i in (1, 2)]
    f = _folder(tmp_path / "final-x", final, {"before": {"A": 7, "B": 4}, "after": {"A": 7, "B": 5}})
    h = _folder(tmp_path / "heldout-x", held, {"before": {"A": 7, "B": 4}})
    return report.figures(f, None, h)


def test_heldout_runs_are_reported_apart_and_not_added_to_the_frozen_totals(runs_heldout):
    """JP5: the held-out section has its own rows and failures; the frozen 'All' row counts only Q1-Q4."""
    assert runs_heldout["final_total"]["main"] == 8 and runs_heldout["final_total"]["passed"] == 8
    held = runs_heldout["heldout"]
    assert held["total"]["main"] == 2 * len(held["rows"]) and held["total"]["passed"] == held["total"]["main"] - 1
    assert [x.split(":")[0] for x in held["failed"]] == ["H3 run 2"]
    text = report.results_md(runs_heldout)
    assert text.index("## Final configuration") < text.index("## Held-out questions")
    block = report.readme_block(runs_heldout)
    assert "**Held-out questions**" in block and "**All questions**: 8 of 8 passed" in block
    assert readme_block_numbers(block) <= numbers(text)


def test_sabotaged_heldout_number_in_the_readme_is_caught(runs_heldout):
    held = runs_heldout["heldout"]["total"]
    block = report.readme_block(runs_heldout).replace(f"{held['passed']} of {held['main']} passed",
                                                      f"{held['main']} of {held['main']} passed").replace(
        f"({report.pct(held['passed'], held['main'])})", "(97 %)")
    assert not readme_block_numbers(block) <= numbers(report.results_md(runs_heldout))
