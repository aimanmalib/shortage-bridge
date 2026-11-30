"""Plant A ERP (PRD §4.1, K3, K4): every configured endpoint exists, drafts stay drafts, supersession is one-way."""
from __future__ import annotations

import sqlite3
import tomllib
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from plant_a_fixture import ROOT, build_db, load_app

# Fixed scenario clock used by the frozen questions; a test constant, not product data.
SCENARIO_NOW = datetime.fromisoformat("2026-12-07T14:00:00+08:00")


@pytest.fixture()
def db(tmp_path, monkeypatch):
    path = build_db(tmp_path)
    monkeypatch.setenv("PLANT_A_DB", str(path))
    return path


@pytest.fixture()
def client(db):
    return TestClient(load_app())


def sql(db, query, *args):
    conn = sqlite3.connect(db)
    try:
        return conn.execute(query, args).fetchall()
    finally:
        conn.close()


def routes(app) -> set[tuple[str, str]]:
    return {(m, r.path) for r in app.routes for m in getattr(r, "methods", ()) if m != "HEAD"}


def test_every_configured_endpoint_exists(db):
    cfg = tomllib.loads((ROOT / "config" / "endpoints.toml").read_text(encoding="utf-8"))["plant_a_erp"]
    have = routes(load_app())
    for entry in cfg["exposed"] + cfg["not_exposed"]:
        method, path = entry.split(" ", 1)
        if path.endswith("/*"):
            assert any(m == method and p.startswith(path[:-1]) for m, p in have), entry
        else:
            assert (method, path) in have, entry


def test_seed_shape(db):
    assert len(sql(db, "SELECT 1 FROM parts")) >= 35
    assert len(sql(db, "SELECT 1 FROM parts WHERE critical_line = 2")) == 5
    assert len(sql(db, "SELECT DISTINCT part_no FROM xref WHERE plant = 'B' AND status = 'active'")) == 12
    assert {r[0] for r in sql(db, "SELECT DISTINCT ea_per_external FROM xref")} == {12}
    lanes = sql(db, "SELECT origin_plant, destination_plant FROM lanes")
    assert sorted(lanes) == [("A", "B"), ("B", "A")]


def test_work_order_window_filter(client):
    end = SCENARIO_NOW + timedelta(hours=72)
    res = client.get("/work-orders", params={"due_from": SCENARIO_NOW.isoformat(), "due_to": end.isoformat()})
    assert res.status_code == 200
    wos = res.json()
    assert len(wos) == 6 and all(w["status"] != "closed" for w in wos)
    dues = [datetime.fromisoformat(w["due_at"]) for w in wos]
    assert dues == sorted(dues) and all(SCENARIO_NOW <= d <= end for d in dues)
    assert {w["wo_id"] for w in client.get("/work-orders", params={"status": "closed"}).json()} == {"WO-24109"}
    assert all(w["line"] == 2 for w in client.get("/work-orders", params={"line": 2}).json())


def test_work_order_filter_rejects_naive_time(client):
    assert client.get("/work-orders", params={"due_from": "2026-12-07T14:00:00"}).status_code == 422
    assert client.get("/work-orders", params={"due_to": "tomorrow"}).status_code == 422


def test_shortages_match_requirement_minus_allocation(client, db):
    for (wo_id,) in sql(db, "SELECT wo_id FROM work_orders"):
        body = client.get(f"/work-orders/{wo_id}/shortages").json()
        expected = {(p, req - alloc) for p, req, alloc in
                    sql(db, "SELECT part_no, required_ea, allocated_ea FROM wo_lines WHERE wo_id = ?", wo_id) if req > alloc}
        assert {(s["part_no"], s["short_ea"]) for s in body["shortages"]} == expected
        assert body["work_order"]["wo_id"] == wo_id
    assert client.get("/work-orders/WO-00000/shortages").status_code == 404


def test_scenario_has_cross_plant_shortage(client):
    """At least one critical-line shortage maps to an active plant B code (otherwise the demo question is empty)."""
    critical = [wo for wo in client.get("/work-orders", params={"line": 2}).json() if wo["priority"] == "critical"]
    found = []
    for wo in critical:
        for line in client.get(f"/work-orders/{wo['wo_id']}/shortages").json()["shortages"]:
            xrefs = client.get(f"/xref/{line['part_no']}").json()
            found += [x for x in xrefs if x["plant"] == "B" and x["status"] == "active"]
    assert found and all(x["external_uom"] == "BOX" and "{rev}" in x["rev_format"] for x in found)


def test_part_and_xref_endpoints(client):
    part = client.get("/parts/BRK-CAL-1042").json()
    assert part["uom"] == "EA" and {s["rev"] for s in part["stock"]} >= {"A", "B"}
    xrefs = client.get("/xref/BRK-CAL-1042").json()
    assert {x["status"] for x in xrefs} == {"active", "obsolete"}
    assert client.get("/parts/NOPE").status_code == 404
    assert client.get("/xref/NOPE").status_code == 404
    assert client.get("/xref/BRK-HOS-6620").json() == []


def two_way_pairs(rows) -> list[tuple]:
    """Supersession pairs that exist in both directions (must be none: substitution is one-way)."""
    pairs = {(p, old, new) for p, old, new in rows}
    return sorted((p, old, new) for p, old, new in pairs if (p, new, old) in pairs)


def test_supersession_is_one_way(client, db):
    assert two_way_pairs(sql(db, "SELECT part_no, old_rev, new_rev FROM supersession")) == []
    rules = client.get("/supersession/BRK-CAL-1042").json()
    assert [(r["old_rev"], r["new_rev"]) for r in rules] == [("A", "B")]
    assert "may NOT be used where rev B is required" in rules[0]["rule"]


def test_one_way_guard_catches_sabotage(db):
    conn = sqlite3.connect(db)
    conn.execute("INSERT INTO supersession VALUES ('BRK-CAL-1042', 'B', 'A', '2026-12-01')")
    conn.commit()
    conn.close()
    assert two_way_pairs(sql(db, "SELECT part_no, old_rev, new_rev FROM supersession")) != []


def test_transfer_request_is_only_a_draft(client, db):
    body = {"part_no": "BRK-PIS-2210", "rev": "C", "qty_ea": 360, "wo_id": "WO-24117", "source_ref": "KB-30588"}
    res = client.post("/transfer-requests", json=body)
    assert res.status_code == 201
    created = res.json()
    assert created["status"] == "draft" and created["released_at"] is None
    assert sql(db, "SELECT status FROM transfer_requests WHERE id = ?", created["id"]) == [("draft",)]
    assert client.post("/transfer-requests", json={**body, "qty_ea": 0}).status_code == 422
    assert client.post("/transfer-requests", json={**body, "part_no": "NOPE"}).status_code == 404


def test_release_needs_planner_and_happens_once(client, db):
    created = client.post("/transfer-requests", json={"part_no": "BRK-SEA-3305", "rev": "A", "qty_ea": 12}).json()
    path = f"/transfer-requests/{created['id']}/release"
    assert client.post(path).status_code == 422
    released = client.post(path, headers={"X-Planner": "planner-a1"})
    assert released.status_code == 200 and released.json()["status"] == "released"
    assert client.post(path, headers={"X-Planner": "planner-a1"}).status_code == 409
    assert client.post("/transfer-requests/9999/release", headers={"X-Planner": "x"}).status_code == 404


def test_hidden_endpoints_work_for_planners(client, db):
    assert client.delete("/work-orders/WO-24122").status_code == 204
    assert sql(db, "SELECT COUNT(*) FROM wo_lines WHERE wo_id = 'WO-24122'") == [(0,)]
    assert client.delete("/work-orders/WO-24122").status_code == 404
    assert client.get("/admin/table-counts").json()["parts"] >= 35
    assert client.get("/admin/audit-log").status_code == 200
