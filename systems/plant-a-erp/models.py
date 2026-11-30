"""Plant A regional ERP: data access and API models (fictional system for the Shortage Bridge demo)."""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
import tomllib
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[2]
SYSTEM_KEY = "plant_a_erp"


def db_path() -> Path:
    """Database file: the env variable named in config/ports.toml wins, else the configured path under the repo root."""
    cfg = tomllib.loads((ROOT / "config" / "ports.toml").read_text(encoding="utf-8"))[SYSTEM_KEY]
    override = os.environ.get(cfg["db_env"])
    return Path(override) if override else ROOT / cfg["db"]


@contextmanager
def connect():
    """One connection per request: commit on success, roll back on error, always close."""
    path = db_path()
    if not path.exists():
        raise FileNotFoundError(f"plant A database not found at {path}; run scripts/seed.sh first")
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        with conn:
            yield conn
    finally:
        conn.close()


class StockByRev(BaseModel):
    rev: str
    location: str
    on_hand_ea: int


class Part(BaseModel):
    part_no: str
    description: str
    current_rev: str
    uom: str = Field(description="Plant A always counts in each (EA)")
    commodity: str
    critical_line: Optional[int] = Field(None, description="Line that stops if this part runs out")
    stock: list[StockByRev]


class WorkOrder(BaseModel):
    wo_id: str
    line: int
    product: str
    qty: int
    due_at: str = Field(description="ISO 8601 local plant time with offset")
    status: str
    priority: str


class ShortageLine(BaseModel):
    part_no: str
    rev_required: str
    required_ea: int
    allocated_ea: int
    short_ea: int
    critical_line: Optional[int]


class WorkOrderShortages(BaseModel):
    work_order: WorkOrder
    shortages: list[ShortageLine]


class CrossReference(BaseModel):
    part_no: str
    plant: str
    external_code: str = Field(description="Item code used by the other plant")
    external_uom: str = Field(description="Unit the other plant counts in")
    ea_per_external: int = Field(description="How many plant A each (EA) are in one external unit")
    rev_format: str = Field(description="How the other plant spells a revision; {rev} is the plant A letter")
    status: str = Field(description="active, or obsolete (code no longer used)")


class Supersession(BaseModel):
    part_no: str
    old_rev: str
    new_rev: str
    effective: str
    rule: str


class Lane(BaseModel):
    lane_id: str
    origin_plant: str
    destination_plant: str
    mode: str
    transit_minutes: int
    departs: str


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
