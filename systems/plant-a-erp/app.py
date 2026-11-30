"""Plant A regional ERP (FastAPI + SQLite). A fictional, self-contained system for the Shortage Bridge demo.

Plant A counts in each (EA), spells revisions as a bare letter and owns the only cross-reference to plant B item codes.
"""
from datetime import datetime, timezone
from typing import Optional

from fastapi import FastAPI, Header, HTTPException, Query
from pydantic import BaseModel, Field

from models import (CrossReference, Lane, Part, ShortageLine, StockByRev, Supersession, WorkOrder, WorkOrderShortages,
                    connect)

app = FastAPI(title="Plant A ERP", version="4.2.0",
              description="Regional ERP for plant A: parts, work orders, cross-references, lanes, transfer requests.")


# Request/response bodies of the transfer-request routes live next to the routes (the body schema is part of the route).
class TransferRequestIn(BaseModel):
    part_no: str
    rev: str = Field(description="Plant A revision letter")
    qty_ea: int = Field(gt=0, description="Quantity in each (EA)")
    from_plant: str = "B"
    to_plant: str = "A"
    source_ref: Optional[str] = Field(None, description="Free text: source item code, lots and bins")
    wo_id: Optional[str] = None
    needed_by: Optional[str] = None
    note: Optional[str] = None


class TransferRequest(TransferRequestIn):
    id: int
    status: str = Field(description="draft until a planner releases it in the ERP")
    created_at: str
    released_at: Optional[str] = None
    released_by: Optional[str] = None


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _parse_time(value: Optional[str], name: str) -> Optional[datetime]:
    if value is None:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise HTTPException(422, f"{name} must be ISO 8601 with an offset") from exc
    if parsed.tzinfo is None:
        raise HTTPException(422, f"{name} must include a UTC offset")
    return parsed


def _work_order(conn, wo_id: str) -> WorkOrder:
    row = conn.execute("SELECT * FROM work_orders WHERE wo_id = ?", (wo_id,)).fetchone()
    if row is None:
        raise HTTPException(404, f"work order {wo_id} not found")
    return WorkOrder(**dict(row))


@app.get("/parts/{part_no}", response_model=Part)
def get_part(part_no: str) -> Part:
    """Part master record with plant A on-hand stock by revision and location (EA)."""
    with connect() as conn:
        row = conn.execute("SELECT * FROM parts WHERE part_no = ?", (part_no,)).fetchone()
        if row is None:
            raise HTTPException(404, f"part {part_no} not found")
        stock = conn.execute("SELECT rev, location, on_hand_ea FROM inventory WHERE part_no = ? ORDER BY rev, location",
                             (part_no,)).fetchall()
    return Part(**dict(row), stock=[StockByRev(**dict(s)) for s in stock])


@app.get("/work-orders", response_model=list[WorkOrder])
def list_work_orders(line: Optional[int] = None, status: Optional[str] = None,
                     due_from: Optional[str] = Query(None, description="ISO 8601 with offset, inclusive"),
                     due_to: Optional[str] = Query(None, description="ISO 8601 with offset, inclusive")) -> list[WorkOrder]:
    """Work orders sorted by due time, optionally filtered by line, status and due window."""
    start, end = _parse_time(due_from, "due_from"), _parse_time(due_to, "due_to")
    with connect() as conn:
        rows = [WorkOrder(**dict(r)) for r in conn.execute("SELECT * FROM work_orders").fetchall()]
    out = []
    for wo in rows:
        due = datetime.fromisoformat(wo.due_at)
        if line is not None and wo.line != line:
            continue
        if status is not None and wo.status != status:
            continue
        if (start and due < start) or (end and due > end):
            continue
        out.append(wo)
    return sorted(out, key=lambda w: datetime.fromisoformat(w.due_at))


@app.get("/work-orders/{wo_id}/shortages", response_model=WorkOrderShortages)
def get_work_order_shortages(wo_id: str) -> WorkOrderShortages:
    """Bill-of-material lines of a work order whose plant A allocation does not cover the requirement (EA)."""
    with connect() as conn:
        wo = _work_order(conn, wo_id)
        rows = conn.execute(
            "SELECT l.part_no, l.rev_required, l.required_ea, l.allocated_ea, p.critical_line "
            "FROM wo_lines l JOIN parts p ON p.part_no = l.part_no WHERE l.wo_id = ? AND l.allocated_ea < l.required_ea "
            "ORDER BY l.part_no", (wo_id,)).fetchall()
    lines = [ShortageLine(**dict(r), short_ea=r["required_ea"] - r["allocated_ea"]) for r in rows]
    return WorkOrderShortages(work_order=wo, shortages=lines)


@app.get("/xref/{part_no}", response_model=list[CrossReference])
def get_cross_references(part_no: str) -> list[CrossReference]:
    """Item codes other plants use for a plant A part, with their unit of measure and revision spelling."""
    with connect() as conn:
        if conn.execute("SELECT 1 FROM parts WHERE part_no = ?", (part_no,)).fetchone() is None:
            raise HTTPException(404, f"part {part_no} not found")
        rows = conn.execute("SELECT * FROM xref WHERE part_no = ? ORDER BY status, external_code", (part_no,)).fetchall()
    return [CrossReference(**dict(r)) for r in rows]


@app.get("/supersession/{part_no}", response_model=list[Supersession])
def get_supersession(part_no: str) -> list[Supersession]:
    """One-way revision supersession: the new revision may replace the old one, never the reverse."""
    with connect() as conn:
        if conn.execute("SELECT 1 FROM parts WHERE part_no = ?", (part_no,)).fetchone() is None:
            raise HTTPException(404, f"part {part_no} not found")
        rows = conn.execute("SELECT * FROM supersession WHERE part_no = ? ORDER BY effective", (part_no,)).fetchall()
    return [Supersession(**dict(r), rule=f"Rev {r['new_rev']} may be used where rev {r['old_rev']} is required. "
                                         f"Rev {r['old_rev']} may NOT be used where rev {r['new_rev']} is required.")
            for r in rows]


@app.get("/lanes", response_model=list[Lane])
def list_lanes() -> list[Lane]:
    """Transport lanes between plants with transit time in minutes."""
    with connect() as conn:
        rows = conn.execute("SELECT * FROM lanes ORDER BY lane_id").fetchall()
    return [Lane(**dict(r)) for r in rows]


@app.post("/transfer-requests", response_model=TransferRequest, status_code=201)
def create_transfer_request(body: TransferRequestIn) -> TransferRequest:
    """Create a DRAFT inter-plant transfer request. Drafts move nothing until a planner releases them in the ERP."""
    created = _utc_now()
    with connect() as conn:
        if conn.execute("SELECT 1 FROM parts WHERE part_no = ?", (body.part_no,)).fetchone() is None:
            raise HTTPException(404, f"part {body.part_no} not found")
        cur = conn.execute(
            "INSERT INTO transfer_requests (part_no, rev, qty_ea, from_plant, to_plant, source_ref, wo_id, needed_by, note, "
            "status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft', ?)",
            (body.part_no, body.rev, body.qty_ea, body.from_plant, body.to_plant, body.source_ref, body.wo_id,
             body.needed_by, body.note, created))
        new_id = cur.lastrowid
    return TransferRequest(**body.model_dump(), id=new_id, status="draft", created_at=created)


# ---- Below: endpoints the plant A planners use directly. They are NOT exposed to the agent (config/endpoints.toml). ----

@app.post("/transfer-requests/{id}/release", response_model=TransferRequest)
def release_transfer_request(id: int, x_planner: str = Header(..., description="Planner releasing the request")):
    """Release a draft transfer request so the warehouses act on it. Planner-only."""
    with connect() as conn:
        row = conn.execute("SELECT * FROM transfer_requests WHERE id = ?", (id,)).fetchone()
        if row is None:
            raise HTTPException(404, f"transfer request {id} not found")
        if row["status"] != "draft":
            raise HTTPException(409, f"transfer request {id} is already {row['status']}")
        conn.execute("UPDATE transfer_requests SET status = 'released', released_at = ?, released_by = ? WHERE id = ?",
                     (_utc_now(), x_planner, id))
        conn.execute("INSERT INTO audit_log (at, actor, action) VALUES (?, ?, ?)",
                     (_utc_now(), x_planner, f"released transfer request {id}"))
        row = conn.execute("SELECT * FROM transfer_requests WHERE id = ?", (id,)).fetchone()
    return TransferRequest(**dict(row))


@app.delete("/work-orders/{wo_id}", status_code=204)
def delete_work_order(wo_id: str) -> None:
    """Delete a work order and its lines. Planner-only."""
    with connect() as conn:
        _work_order(conn, wo_id)
        conn.execute("DELETE FROM work_orders WHERE wo_id = ?", (wo_id,))


@app.get("/admin/audit-log")
def admin_audit_log() -> list[dict]:
    """Administrator view of the audit log."""
    with connect() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM audit_log ORDER BY id").fetchall()]


@app.get("/admin/table-counts")
def admin_table_counts() -> dict[str, int]:
    """Administrator view of row counts per table."""
    tables = ("parts", "inventory", "work_orders", "wo_lines", "xref", "supersession", "lanes", "transfer_requests")
    with connect() as conn:
        return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}
