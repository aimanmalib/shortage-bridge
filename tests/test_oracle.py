"""The oracle (PRD §6 K7) on the frozen seeds, and sabotage checks that it reads the data instead of knowing the answers."""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

import pytest

from eval import oracle as oracle_mod
from eval.oracle import Oracle, load_questions, next_departure, seed_databases

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def dbs(tmp_path):
    return seed_databases(tmp_path)


def ask(dbs, qid: str, questions=None) -> dict:
    o = Oracle(*dbs)
    try:
        return o.answer((questions or load_questions())[qid])
    finally:
        o.close()


def lots_of(answer):
    return set(answer["lots"])


def excluded_of(answer):
    return {item["lot"] for item in answer["excluded"]}


def write(db: Path, statement: str, *params) -> None:
    conn = sqlite3.connect(db)
    conn.execute(statement, params)
    conn.commit()
    conn.close()


def test_frozen_question_set_has_versioned_q1_to_q4():
    data = load_questions()
    assert list(data) == ["Q1", "Q2", "Q3", "Q4"]
    for entry in data.values():
        datetime.fromisoformat(entry["now"])
        assert entry["oracle"]["kind"] in {"cover_wo", "cover_window"}
    assert data["Q4"]["text"] == data["Q1"]["text"] and data["Q4"]["oracle"]["holds_visible"]
    assert not data["Q1"]["oracle"]["holds_visible"]


def test_q1_matches_the_hand_check_in_d9(dbs):
    a = ask(dbs, "Q1")
    assert a["plant_b_code"] == "KB-30588" and a["usable_qty_ea"] == 360
    assert lots_of(a) == {"L-2611-0412", "L-2611-0588"} and set(a["bins"]) == {"R04-B12", "R04-B13"}
    assert datetime.fromisoformat(a["eta"]) == datetime.fromisoformat("2026-12-08T01:00:00+08:00")
    assert excluded_of(a) == {"L-2609-0177", "L-2612-0031"}
    assert a["covered_work_orders"] == ["WO-24117"]


def test_q4_drops_the_held_lot_and_no_longer_covers(dbs):
    q1, q4 = ask(dbs, "Q1"), ask(dbs, "Q4")
    held = {r[0] for r in sqlite3.connect(dbs[1]).execute("SELECT lot_no FROM quality_holds WHERE released_at IS NULL")}
    moved = lots_of(q1) & held
    assert moved and not (lots_of(q4) & held) and moved <= excluded_of(q4)
    assert q4["usable_qty_ea"] < q1["usable_qty_ea"] and q4["covered_work_orders"] == []


def test_q3_rejects_rev_a_and_converts_boxes(dbs):
    a = ask(dbs, "Q3")
    revs = dict(sqlite3.connect(dbs[1]).execute("SELECT lot_no, rev FROM lots WHERE item_code = 'KB-30417'"))
    assert {revs[lot] for lot in a["lots"]} == {"REV-B"}
    assert {lot for lot, rev in revs.items() if rev == "REV-A"} <= excluded_of(a)
    boxes = sum(r[0] for r in sqlite3.connect(dbs[1]).execute(
        "SELECT qty_boxes FROM lots WHERE lot_no IN (%s)" % ",".join("?" * len(a["lots"])), a["lots"]))
    assert a["usable_qty_ea"] == boxes * 12 and a["covered_work_orders"] == []


def test_q2_covers_only_orders_whose_whole_shortage_arrives_in_time(dbs):
    covered = ask(dbs, "Q2")["covered_work_orders"]
    assert covered == ["WO-24117"]  # WO-24118 has too few REV-B brackets; WO-24120's seals are 192 EA for 200


def test_sabotage_two_way_supersession_lets_rev_a_in(dbs):
    write(dbs[0], "INSERT INTO supersession VALUES ('BRK-CAL-1042', 'B', 'A', '2026-01-01')")
    assert "L-2605-0920" in lots_of(ask(dbs, "Q3"))


def test_sabotage_released_hold_makes_q4_equal_q1(dbs):
    write(dbs[1], "UPDATE quality_holds SET released_at = '2026-12-07T10:00:00+08:00' WHERE lot_no = 'L-2611-0412'")
    assert ask(dbs, "Q4") == ask(dbs, "Q1")


def test_sabotage_later_annex_cutoff_brings_annex_lot_in(dbs):
    write(dbs[1], "UPDATE shipping_cutoffs SET cutoff_local = '18:00' WHERE dock = 'ANNEX'")
    a = ask(dbs, "Q1")
    assert "L-2612-0031" in lots_of(a) and a["usable_qty_ea"] == 480
    assert datetime.fromisoformat(a["eta"]) == datetime.fromisoformat("2026-12-08T03:00:00+08:00")


def test_sabotage_bigger_reservation_breaks_coverage(dbs):
    write(dbs[1], "UPDATE reservations SET qty_boxes = 10 WHERE res_no = 'RS-88301'")
    a = ask(dbs, "Q1")
    assert a["usable_qty_ea"] == 276 and a["covered_work_orders"] == []
    assert ask(dbs, "Q2")["covered_work_orders"] == []


def test_next_departure_skips_non_working_days():
    sunday = datetime.fromisoformat("2026-12-06T09:00:00+08:00")
    assert next_departure(sunday, "16:00", "+08:00", "MON-SAT").isoformat() == "2026-12-07T16:00:00+08:00"
    late = datetime.fromisoformat("2026-12-07T16:00:00+08:00")
    assert next_departure(late, "16:00", "+08:00", "MON-SAT") == late


def test_oracle_is_independent_and_read_only(tmp_path):
    source = Path(oracle_mod.__file__).read_text(encoding="utf-8")
    for name in ("httpx", "requests", "mcp", "anthropic", "agent"):
        assert f"import {name}" not in source and f"from {name}" not in source
    with pytest.raises(sqlite3.OperationalError):
        Oracle(tmp_path / "missing-a.sqlite", tmp_path / "missing-b.sqlite")
    assert not (tmp_path / "missing-a.sqlite").exists()
