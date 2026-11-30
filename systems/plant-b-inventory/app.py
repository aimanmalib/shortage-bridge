"""Plant B inventory (Flask + SQLite). A fictional, self-contained system for the Shortage Bridge demo.

Built by a different team from the plant A ERP: item codes instead of part numbers, whole boxes instead of each, revisions
spelled "REV-x", stock held as lots in rack-bins at two docks, camelCase JSON. It knows nothing about plant A part numbers.
"""
from __future__ import annotations

import os
import sqlite3
import tomllib
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from flask import Flask, abort, jsonify, request

ROOT = Path(__file__).resolve().parents[2]
SYSTEM_KEY = "plant_b_inventory"

app = Flask(__name__)


def db_path() -> Path:
    """Database file: the env variable named in config/ports.toml wins, else the configured path under the repo root."""
    cfg = tomllib.loads((ROOT / "config" / "ports.toml").read_text(encoding="utf-8"))[SYSTEM_KEY]
    override = os.environ.get(cfg["db_env"])
    return Path(override) if override else ROOT / cfg["db"]


@contextmanager
def db():
    """One connection per request: commit on success, roll back on error, always close."""
    path = db_path()
    if not path.exists():
        raise FileNotFoundError(f"plant B database not found at {path}; run scripts/seed.sh first")
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def item_or_404(conn, code: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM items WHERE item_code = ?", (code,)).fetchone()
    if row is None:
        abort(404, description=f"item {code} not found")
    return row


def item_json(row: sqlite3.Row) -> dict:
    return {"itemCode": row["item_code"], "description": row["descr"], "family": row["family"], "uom": row["uom"],
            "boxQty": row["box_qty"], "active": bool(row["active"])}


def lot_json(row: sqlite3.Row) -> dict:
    return {"lotNo": row["lot_no"], "rev": row["rev"], "qtyBoxes": row["qty_boxes"], "rackBin": row["rack_bin"],
            "dock": row["dock"], "receivedOn": row["received_on"]}


@app.errorhandler(404)
@app.errorhandler(400)
def json_error(err):
    return jsonify({"error": err.description}), err.code


@app.route("/api/items", methods=["GET"])
def list_items():
    """Item master. Optional filters: family, q (text in code or description), includeInactive=1."""
    family, text = request.args.get("family"), request.args.get("q", "").strip().lower()
    include_inactive = request.args.get("includeInactive") == "1"
    with db() as conn:
        rows = conn.execute("SELECT * FROM items ORDER BY item_code").fetchall()
    out = [item_json(r) for r in rows
           if (include_inactive or r["active"]) and (family is None or r["family"] == family)
           and (not text or text in r["item_code"].lower() or text in r["descr"].lower())]
    return jsonify(out)


@app.route("/api/items/<code>/stock", methods=["GET"])
def item_stock(code: str):
    """On-hand lots of one item, in whole boxes (see boxQty for units per box), with rack-bin and dock."""
    with db() as conn:
        item = item_or_404(conn, code)
        lots = conn.execute("SELECT * FROM lots WHERE item_code = ? AND qty_boxes > 0 ORDER BY received_on, lot_no",
                            (code,)).fetchall()
    return jsonify({"itemCode": code, "uom": item["uom"], "boxQty": item["box_qty"],
                    "totalBoxes": sum(r["qty_boxes"] for r in lots), "lots": [lot_json(r) for r in lots]})


@app.route("/api/items/<code>/reservations", methods=["GET"])
def item_reservations(code: str):
    """Boxes already promised to plant B's own orders, per lot."""
    with db() as conn:
        item_or_404(conn, code)
        rows = conn.execute("SELECT * FROM reservations WHERE item_code = ? ORDER BY need_date, res_no",
                            (code,)).fetchall()
    return jsonify({"itemCode": code, "uom": "BX", "reservations": [
        {"resNo": r["res_no"], "lotNo": r["lot_no"], "qtyBoxes": r["qty_boxes"], "forOrder": r["for_order"],
         "needDate": r["need_date"]} for r in rows]})


@app.route("/api/shipping/cutoffs", methods=["GET"])
def shipping_cutoffs():
    """Daily outbound cutoff per dock, in plant B local time. Stock leaves a dock only at that dock's cutoff."""
    with db() as conn:
        rows = conn.execute("SELECT * FROM shipping_cutoffs ORDER BY dock").fetchall()
    return jsonify({"plant": "B", "cutoffs": [
        {"dock": r["dock"], "cutoffLocal": r["cutoff_local"], "utcOffset": r["utc_offset"], "days": r["days"],
         "note": r["note"]} for r in rows]})


# ---- Below: endpoints plant B staff use directly. They are NOT exposed to the agent (config/endpoints.toml). ----

@app.route("/api/adjustments", methods=["POST"])
def post_adjustment():
    """Adjust a lot's box count (cycle count, scrap). Warehouse staff only."""
    body = request.get_json(silent=True) or {}
    lot_no, delta, user = body.get("lotNo"), body.get("deltaBoxes"), body.get("user")
    if not lot_no or not isinstance(delta, int) or isinstance(delta, bool) or delta == 0 or not user:
        abort(400, description="lotNo, a non-zero integer deltaBoxes and user are required")
    with db() as conn:
        lot = conn.execute("SELECT * FROM lots WHERE lot_no = ?", (lot_no,)).fetchone()
        if lot is None:
            abort(404, description=f"lot {lot_no} not found")
        if lot["qty_boxes"] + delta < 0:
            abort(400, description="adjustment would make the lot negative")
        conn.execute("UPDATE lots SET qty_boxes = qty_boxes + ? WHERE lot_no = ?", (delta, lot_no))
        conn.execute("INSERT INTO audit (at, who, what) VALUES (?, ?, ?)",
                     (now_iso(), user, f"adjusted {lot_no} by {delta} BX: {body.get('reason', '')}".strip()))
        lot = conn.execute("SELECT * FROM lots WHERE lot_no = ?", (lot_no,)).fetchone()
    return jsonify(lot_json(lot)), 201


@app.route("/api/lots/<id>", methods=["DELETE"])
def delete_lot(id: str):
    """Remove a lot (id = lot number) with its reservations and holds. Warehouse staff only."""
    lot_no = id
    with db() as conn:
        if conn.execute("SELECT 1 FROM lots WHERE lot_no = ?", (lot_no,)).fetchone() is None:
            abort(404, description=f"lot {lot_no} not found")
        for table in ("reservations", "quality_holds", "lots"):
            conn.execute(f"DELETE FROM {table} WHERE lot_no = ?", (lot_no,))
    return "", 204


@app.route("/api/admin/audit", methods=["GET"])
def admin_audit():
    """Administrator view of the audit trail."""
    with db() as conn:
        return jsonify([dict(r) for r in conn.execute("SELECT * FROM audit ORDER BY id").fetchall()])


@app.route("/api/admin/stats", methods=["GET"])
def admin_stats():
    """Administrator view of row counts per table."""
    tables = ("items", "lots", "reservations", "shipping_cutoffs", "quality_holds", "audit")
    with db() as conn:
        return jsonify({t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables})


if __name__ == "__main__":
    cfg = tomllib.loads((ROOT / "config" / "ports.toml").read_text(encoding="utf-8"))[SYSTEM_KEY]
    app.run(host=cfg["host"], port=cfg["port"])
