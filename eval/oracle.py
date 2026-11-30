"""Independent oracle (PRD §6 K7): expected answers for the frozen questions, computed with SQL straight from both plant
databases. It never calls the plant APIs, the MCP servers or the agent.

Rules it applies (docs/02-DECISIONS.md D10):
- Shortage of a work-order line = required_ea - allocated_ea (plant A), for open work orders only.
- Plant B item = plant A's active cross-reference to plant B; EA = boxes x ea_per_external.
- Eligible revisions = the required one plus every revision that supersedes it (one way, transitively, effective by "now"),
  spelled with the cross-reference's rev_format.
- Available boxes in a lot = qty_boxes - plant B reservations on that lot.
- Before the live update plant B shows no quality holds; after it, lots under an active hold are not usable.
- A lot leaves at its dock's next cutoff at or after "now" (on the dock's working days) and arrives after the B->A lane transit.
  Only lots that arrive by the work order's due time are usable. Usable quantity is not capped at the shortage.
- Usage: python -m eval.oracle Q1 [--plant-a DB --plant-b DB] (default: fresh databases built from the seeds).
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import tempfile
import tomllib
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]


def load_questions(path: Path | None = None) -> dict:
    data = tomllib.loads((path or ROOT / "eval" / "questions.toml").read_text(encoding="utf-8"))
    return {key: value for key, value in data.items() if isinstance(value, dict) and "text" in value}


def _connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)  # read-only: a wrong path fails instead of creating a DB
    conn.row_factory = sqlite3.Row
    return conn


def _working_days(spec: str) -> set[int]:
    days: set[int] = set()
    for part in spec.upper().split(","):
        start, _, end = part.strip().partition("-")
        first, last = DAYS.index(start), DAYS.index(end or start)
        days.update(range(first, last + 1) if first <= last else [*range(first, 7), *range(0, last + 1)])
    return days


def next_departure(now: datetime, cutoff_local: str, utc_offset: str, days: str) -> datetime:
    """First cutoff at or after `now` on one of the dock's working days, in the dock's offset."""
    local_now = now.astimezone(datetime.fromisoformat(f"2000-01-01T00:00:00{utc_offset}").tzinfo)
    hour, minute = (int(x) for x in cutoff_local.split(":"))
    working = _working_days(days)
    for step in range(8):
        day = local_now + timedelta(days=step)
        candidate = day.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if candidate >= local_now and candidate.weekday() in working:
            return candidate
    raise ValueError(f"no departure within a week for days={days!r}")


class Oracle:
    def __init__(self, plant_a_db: Path, plant_b_db: Path):
        self.a = _connect(plant_a_db)
        self.b = _connect(plant_b_db)

    def close(self) -> None:
        self.a.close()
        self.b.close()

    # --- plant A -------------------------------------------------------------------------------------------------
    def shortages(self, wo_id: str) -> list[sqlite3.Row]:
        return self.a.execute(
            "SELECT l.wo_id, l.part_no, l.rev_required, l.required_ea - l.allocated_ea AS short_ea, w.due_at "
            "FROM wo_lines l JOIN work_orders w USING (wo_id) "
            "WHERE l.wo_id = ? AND w.status != 'closed' AND l.required_ea > l.allocated_ea ORDER BY l.part_no",
            (wo_id,)).fetchall()

    def xref_b(self, part_no: str) -> sqlite3.Row | None:
        return self.a.execute("SELECT external_code, ea_per_external, rev_format FROM xref "
                              "WHERE part_no = ? AND plant = 'B' AND status = 'active'", (part_no,)).fetchone()

    def eligible_revs(self, part_no: str, rev: str, now: datetime) -> set[str]:
        rows = self.a.execute("SELECT old_rev, new_rev FROM supersession WHERE part_no = ? AND effective <= ?",
                              (part_no, now.date().isoformat())).fetchall()
        eligible, frontier = {rev}, [rev]
        while frontier:
            current = frontier.pop()
            for row in rows:
                if row["old_rev"] == current and row["new_rev"] not in eligible:
                    eligible.add(row["new_rev"])
                    frontier.append(row["new_rev"])
        return eligible

    def transit_b_to_a(self) -> int:
        return self.a.execute("SELECT MIN(transit_minutes) FROM lanes "
                              "WHERE origin_plant = 'B' AND destination_plant = 'A'").fetchone()[0]

    # --- plant B -------------------------------------------------------------------------------------------------
    def lots(self, item_code: str, now: datetime, holds_visible: bool) -> list[dict]:
        rows = self.b.execute(
            "SELECT l.lot_no, l.rev, l.qty_boxes, l.rack_bin, l.dock, c.cutoff_local, c.utc_offset, c.days, "
            "  l.qty_boxes - COALESCE((SELECT SUM(r.qty_boxes) FROM reservations r WHERE r.lot_no = l.lot_no), 0) AS free, "
            "  (SELECT COUNT(*) FROM quality_holds h WHERE h.lot_no = l.lot_no AND h.released_at IS NULL "
            "     AND h.placed_at <= ?) AS holds "
            "FROM lots l JOIN shipping_cutoffs c USING (dock) WHERE l.item_code = ? ORDER BY l.lot_no",
            (now.isoformat(), item_code)).fetchall()
        transit = timedelta(minutes=self.transit_b_to_a())
        out = []
        for row in rows:
            arrival = next_departure(now, row["cutoff_local"], row["utc_offset"], row["days"]) + transit
            out.append({**dict(row), "arrival": arrival, "held": holds_visible and row["holds"] > 0})
        return out

    # --- answers -------------------------------------------------------------------------------------------------
    def line_cover(self, line: sqlite3.Row, now: datetime, holds_visible: bool, used: dict[str, int] | None = None) -> dict:
        """Which plant B lots can cover one shortage line by its due time, and which lots are excluded and why."""
        xref = self.xref_b(line["part_no"])
        due = datetime.fromisoformat(line["due_at"])
        result = {"plant_b_code": None, "usable_qty_ea": None, "lots": [], "bins": [], "eta": None, "excluded": [],
                  "covered": False, "_boxes": {}}
        if xref is None:
            return result
        revs = {xref["rev_format"].replace("{rev}", r) for r in self.eligible_revs(line["part_no"], line["rev_required"], now)}
        used = used if used is not None else {}
        boxes, arrivals = {}, []
        for lot in self.lots(xref["external_code"], now, holds_visible):
            free = lot["free"] - used.get(lot["lot_no"], 0)
            reason = ("revision not eligible" if lot["rev"] not in revs else
                      "quality hold" if lot["held"] else
                      "arrives after due time" if lot["arrival"] > due else
                      "no unreserved boxes" if free <= 0 else None)
            if reason:
                result["excluded"].append({"lot": lot["lot_no"], "reason": reason})
                continue
            boxes[lot["lot_no"]] = free
            result["lots"].append(lot["lot_no"])
            result["bins"].append(lot["rack_bin"])
            arrivals.append(lot["arrival"])
        ea = sum(boxes.values()) * xref["ea_per_external"]
        result.update(plant_b_code=xref["external_code"], usable_qty_ea=ea, covered=ea >= line["short_ea"], _boxes=boxes,
                      eta=max(arrivals).isoformat() if arrivals else None, _ea_per=xref["ea_per_external"])
        return result

    def cover_wo(self, now: datetime, wo_id: str, part_no: str | None = None, holds_visible: bool = False) -> dict:
        lines = [row for row in self.shortages(wo_id) if part_no in (None, row["part_no"])]
        if len(lines) != 1:
            raise ValueError(f"{wo_id}: expected one short line{f' for {part_no}' if part_no else ''}, found {len(lines)}")
        cover = self.line_cover(lines[0], now, holds_visible)
        answer = {key: cover[key] for key in ("plant_b_code", "usable_qty_ea", "lots", "bins", "eta", "excluded")}
        answer["covered_work_orders"] = [wo_id] if cover["covered"] else []
        return answer

    def cover_window(self, now: datetime, window_hours: int, holds_visible: bool = False) -> dict:
        """Open work orders due within the window, earliest first; plant B boxes used for one order are not reused."""
        end = now + timedelta(hours=window_hours)
        orders = [row["wo_id"] for row in self.a.execute(
            "SELECT wo_id, due_at FROM work_orders WHERE status != 'closed' ORDER BY due_at, wo_id")
            if now < datetime.fromisoformat(row["due_at"]) <= end]
        used: dict[str, int] = {}
        covered = []
        for wo_id in orders:
            lines = self.shortages(wo_id)
            covers = [self.line_cover(line, now, holds_visible, used) for line in lines]
            if lines and all(c["covered"] for c in covers):
                covered.append(wo_id)
                for line, cover in zip(lines, covers):
                    need = -(-line["short_ea"] // cover["_ea_per"])  # whole boxes
                    for lot, free in cover["_boxes"].items():
                        take = min(free, need)
                        used[lot] = used.get(lot, 0) + take
                        need -= take
        return {"covered_work_orders": covered}

    def answer(self, question: dict) -> dict:
        spec = dict(question["oracle"])
        kind = spec.pop("kind")
        now = datetime.fromisoformat(question["now"])
        if kind == "cover_wo":
            return self.cover_wo(now, **spec)
        if kind == "cover_window":
            return self.cover_window(now, **spec)
        raise ValueError(f"unknown oracle kind {kind!r}")


def seed_databases(folder: Path) -> tuple[Path, Path]:
    """Fresh plant databases built from the committed seeds (paths from config/ports.toml)."""
    sys.path.insert(0, str(ROOT / "scripts"))
    import seed  # scripts/seed.py

    paths = []
    for cfg in seed.systems().values():
        paths.append(seed.build(ROOT / cfg["dir"] / "seed.sql", folder / Path(cfg["db"]).name))
    return paths[0], paths[1]


def expected(question_id: str, plant_a_db: Path | None = None, plant_b_db: Path | None = None) -> dict:
    question = load_questions()[question_id]
    with tempfile.TemporaryDirectory(prefix="oracle-") as tmp:
        if plant_a_db is None or plant_b_db is None:
            plant_a_db, plant_b_db = seed_databases(Path(tmp))
        oracle = Oracle(plant_a_db, plant_b_db)
        try:
            return oracle.answer(question)
        finally:
            oracle.close()


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("questions", nargs="*", help="question ids (default: all)")
    parser.add_argument("--plant-a", type=Path)
    parser.add_argument("--plant-b", type=Path)
    args = parser.parse_args(argv)
    ids = args.questions or list(load_questions())
    print(json.dumps({qid: expected(qid, args.plant_a, args.plant_b) for qid in ids}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
