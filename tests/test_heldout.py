"""Held-out questions (JP5, D35): a separate file scored by the unchanged oracle, never mixed into the frozen set."""
from __future__ import annotations

import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from eval import run_eval
from eval.oracle import expected, load_questions, seed_databases

ROOT = Path(__file__).resolve().parents[1]
HELDOUT = ROOT / "eval" / "heldout.toml"


@pytest.fixture()
def dbs(tmp_path):
    return seed_databases(tmp_path)


def test_heldout_file_is_separate_from_the_frozen_questions():
    held, frozen = load_questions(HELDOUT), load_questions()
    assert 3 <= len(held) <= 5
    assert not set(held) & set(frozen)
    assert not {" ".join(q["text"].split()) for q in held.values()} & {" ".join(q["text"].split()) for q in frozen.values()}
    assert tomllib.loads(HELDOUT.read_text(encoding="utf-8"))["version"] >= 1


def test_oracle_answers_every_heldout_question_without_changes(dbs):
    kinds = set()
    for qid, question in load_questions(HELDOUT).items():
        answer = run_eval.oracle_answer(question, *dbs)
        assert "covered_work_orders" in answer, qid
        kinds.add(question["oracle"]["kind"])
    assert kinds == {"cover_wo", "cover_window"}


def test_one_heldout_work_order_cannot_be_covered(dbs):
    """At least one cover_wo question whose correct answer is "no": some stock usable, not enough for the shortage."""
    noes = [qid for qid, q in load_questions(HELDOUT).items() if q["oracle"]["kind"] == "cover_wo"
            and (a := run_eval.oracle_answer(q, *dbs))["covered_work_orders"] == [] and a["usable_qty_ea"]]
    assert noes


def test_oracle_answer_matches_expected_for_the_frozen_questions(dbs):
    for qid in ("Q1", "Q2", "Q3"):
        assert run_eval.oracle_answer(load_questions()[qid], *dbs) == expected(qid, *dbs)


def test_questions_option_selects_the_heldout_file():
    """--questions must not collide with the positional question ids (both were once parsed into one name)."""
    out = subprocess.run([sys.executable, "-m", "eval.run_eval", "--questions", str(HELDOUT), "--n", "3", "--dry-run"],
                         cwd=ROOT, capture_output=True, text=True, check=True).stdout
    assert f"each of {', '.join(load_questions(HELDOUT))};" in out
    default = subprocess.run([sys.executable, "-m", "eval.run_eval", "--dry-run"], cwd=ROOT, capture_output=True,
                             text=True, check=True).stdout
    assert "each of Q1, Q2, Q3, Q4;" in default
