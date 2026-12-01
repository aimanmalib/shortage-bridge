"""Plant B inventory (PRD §4.2, K2, K3, K4): its own conventions, every configured endpoint, the live-update patch."""
from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import tomllib

import pytest
from fastapi.testclient import TestClient

import plant_a_fixture
from plant_b_fixture import APP_DIR, PATCH, ROOT, build_db, load_app, seed

ENDPOINTS = tomllib.loads((ROOT / "config" / "endpoints.toml").read_text(encoding="utf-8"))["plant_b_inventory"]
UPDATES = ENDPOINTS["live_update"]
UPDATE_ENDPOINTS = [e for u in UPDATES.values() for e in u["endpoints"]]
INBOUND = ROOT / UPDATES["inbound"]["patch"]


@pytest.fixture()
def db(tmp_path, monkeypatch):
    path = build_db(tmp_path)
    monkeypatch.setenv("PLANT_B_DB", str(path))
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
    return {(m.upper(), path) for path, ops in app.openapi()["paths"].items() for m in ops}


def has_route(have, entry: str) -> bool:
    method, path = entry.split(" ", 1)
    if path.endswith("/*"):
        return any(m == method and p.startswith(path[:-1]) for m, p in have)
    return (method, path) in have


def test_every_configured_endpoint_exists_and_holds_route_waits_for_patch(db):
    have = routes(load_app())
    for entry in ENDPOINTS["exposed"] + ENDPOINTS["not_exposed"]:
        assert has_route(have, entry), entry
    for entry in UPDATE_ENDPOINTS:
        assert not has_route(have, entry), f"{entry} must only arrive with the patch"


def test_seed_shape(db):
    assert 20 <= len(sql(db, "SELECT 1 FROM items")) <= 30
    assert len(sql(db, "SELECT 1 FROM reservations")) == 3
    assert {d for (d,) in sql(db, "SELECT dock FROM shipping_cutoffs")} == {"MAIN", "ANNEX"}
    assert sql(db, "SELECT COUNT(*) FROM quality_holds")[0][0] >= 1
    revs = {r for (r,) in sql(db, "SELECT DISTINCT rev FROM lots")}
    assert revs and all(r.startswith("REV-") for r in revs)


def a_xref_rows(tmp_path):
    a_db = plant_a_fixture.build_db(tmp_path)
    return sql(a_db, "SELECT part_no, external_code, ea_per_external, status FROM xref WHERE plant = 'B'")


def box_mismatches(xref_rows, b_db) -> list[tuple]:
    """Active plant A cross-references whose EA-per-box differs from plant B's own box size (or whose code B lacks)."""
    boxes = dict(sql(b_db, "SELECT item_code, box_qty FROM items"))
    return [(part, code, ea, boxes.get(code)) for part, code, ea, status in xref_rows
            if status == "active" and boxes.get(code) != ea]


def test_cross_reference_codes_and_box_size_agree_with_plant_a(tmp_path, db):
    rows = a_xref_rows(tmp_path)
    active = {code for _, code, _, status in rows if status == "active"}
    assert len(active) == 12
    assert box_mismatches(rows, db) == []
    obsolete = [code for _, code, _, status in rows if status == "obsolete"]
    assert obsolete and sql(db, "SELECT active FROM items WHERE item_code = ?", obsolete[0]) == [(0,)]


def test_unit_guard_catches_sabotage(tmp_path, db):
    conn = sqlite3.connect(db)
    conn.execute("UPDATE items SET box_qty = 1 WHERE item_code = 'KB-30588'")
    conn.commit()
    conn.close()
    assert [m[1] for m in box_mismatches(a_xref_rows(tmp_path), db)] == ["KB-30588"]


def test_stock_is_in_boxes_and_matches_lots(client, db):
    for (code,) in sql(db, "SELECT item_code FROM items"):
        body = client.get(f"/api/items/{code}/stock").json()
        assert body["uom"] == "BX" and isinstance(body["boxQty"], int)
        expected = {(lot, q) for lot, q in sql(db, "SELECT lot_no, qty_boxes FROM lots WHERE item_code = ? AND qty_boxes > 0",
                                                code)}
        assert {(l["lotNo"], l["qtyBoxes"]) for l in body["lots"]} == expected
        assert body["totalBoxes"] == sum(q for _, q in expected)
        assert all("hold" not in key.lower() for lot in body["lots"] for key in lot), "stock must not reveal holds"
    assert client.get("/api/items/NOPE/stock").status_code == 404


def test_items_filters(client):
    active = client.get("/api/items").json()
    assert all(i["active"] for i in active)
    everything = client.get("/api/items", params={"includeInactive": "1"}).json()
    assert len(everything) > len(active)
    family = active[0]["family"]
    assert {i["family"] for i in client.get("/api/items", params={"family": family}).json()} == {family}
    code = active[0]["itemCode"]
    assert [i["itemCode"] for i in client.get("/api/items", params={"q": code.lower()}).json()] == [code]


def test_reservations_and_cutoffs(client, db):
    for item, lot, qty in sql(db, "SELECT item_code, lot_no, qty_boxes FROM reservations"):
        body = client.get(f"/api/items/{item}/reservations").json()
        assert {"lotNo": lot, "qtyBoxes": qty}.items() <= next(r for r in body["reservations"] if r["lotNo"] == lot).items()
    assert client.get("/api/items/NOPE/reservations").status_code == 404
    cutoffs = client.get("/api/shipping/cutoffs").json()["cutoffs"]
    for c in cutoffs:
        hh, mm = c["cutoffLocal"].split(":")
        assert 0 <= int(hh) < 24 and 0 <= int(mm) < 60 and c["utcOffset"].startswith(("+", "-"))


def test_holds_data_exists_before_the_endpoint(client, db):
    lots_on_hold = {lot for (lot,) in sql(db, "SELECT lot_no FROM quality_holds WHERE released_at IS NULL")}
    assert lots_on_hold
    assert client.get("/api/items/KB-30588/quality-holds").status_code == 404


def clean_git_env() -> dict:
    """git apply must not follow GIT_* variables a hook may have set (they point at the real repository)."""
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def test_patch_applies_and_adds_quality_holds(tmp_path, db, monkeypatch):
    work = tmp_path / "copy"
    shutil.copytree(APP_DIR, work / "systems" / "plant-b-inventory", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "config", work / "config")
    for args in (["--check"], []):
        subprocess.run(["git", "apply", *args, str(PATCH)], cwd=work, env=clean_git_env(), check=True)
    patched = load_app(work / "systems" / "plant-b-inventory" / "app.py", "plant_b_app_patched")
    have = routes(patched)
    for entry in ENDPOINTS["exposed"] + UPDATES["quality-holds"]["endpoints"] + ENDPOINTS["not_exposed"]:
        assert has_route(have, entry), entry
    client = TestClient(patched)
    for (item,) in sql(db, "SELECT DISTINCT item_code FROM lots"):
        holds = client.get(f"/api/items/{item}/quality-holds").json()["holds"]
        expected = sql(db, "SELECT h.hold_no, h.released_at IS NULL FROM quality_holds h JOIN lots l USING (lot_no) "
                           "WHERE l.item_code = ?", item)
        assert {(h["holdNo"], h["status"] == "active") for h in holds} == {(n, bool(a)) for n, a in expected}
    assert client.get("/api/items/NOPE/quality-holds").status_code == 404
    assert (APP_DIR / "app.py").read_text() != (work / "systems" / "plant-b-inventory" / "app.py").read_text()


def test_hidden_endpoints_work_for_staff(client, db):
    lot, before = sql(db, "SELECT lot_no, qty_boxes FROM lots ORDER BY lot_no LIMIT 1")[0]
    res = client.post("/api/adjustments", json={"lotNo": lot, "deltaBoxes": -1, "reason": "damaged", "user": "wh-b3"})
    assert res.status_code == 201 and res.json()["qtyBoxes"] == before - 1
    for bad in ({"lotNo": lot, "deltaBoxes": 0, "user": "x"}, {"lotNo": lot, "deltaBoxes": -10_000, "user": "x"},
                {"lotNo": lot, "deltaBoxes": "1", "user": "x"}, {"lotNo": lot, "deltaBoxes": 1}):
        assert client.post("/api/adjustments", json=bad).status_code == 400
    assert client.post("/api/adjustments", json={"lotNo": "L-0", "deltaBoxes": 1, "user": "x"}).status_code == 404
    held = sql(db, "SELECT lot_no FROM quality_holds LIMIT 1")[0][0]
    assert client.delete(f"/api/lots/{held}").status_code == 204
    assert sql(db, "SELECT COUNT(*) FROM quality_holds WHERE lot_no = ?", held) == [(0,)]
    assert client.delete(f"/api/lots/{held}").status_code == 404
    stats = client.get("/api/admin/stats").json()
    assert stats["items"] >= 20
    assert any("adjusted" in a["what"] for a in client.get("/api/admin/audit").json())


def usable_boxes(db, item, rev, dock, exclude_held: bool) -> int:
    """Boxes of one revision at one dock, net of plant B reservations, optionally without lots on an active QA hold."""
    held = "AND l.lot_no NOT IN (SELECT lot_no FROM quality_holds WHERE released_at IS NULL)" if exclude_held else ""
    return sql(db, "SELECT COALESCE(SUM(l.qty_boxes - COALESCE((SELECT SUM(r.qty_boxes) FROM reservations r "
                   f"WHERE r.lot_no = l.lot_no), 0)), 0) FROM lots l WHERE l.item_code = ? AND l.rev = ? AND l.dock = ? {held}",
               item, rev, dock)[0][0]


def test_scenario_story_changes_after_the_holds_endpoint(tmp_path, db):
    """The data story the frozen questions use (PRD §8): main-dock stock covers the critical shortage until the QA hold
    becomes visible; the revision trap leaves only the REV-B boxes of the caliper bracket."""
    a_db = plant_a_fixture.build_db(tmp_path)
    short = dict(((wo, part), req - alloc) for wo, part, req, alloc in
                 sql(a_db, "SELECT wo_id, part_no, required_ea, allocated_ea FROM wo_lines WHERE allocated_ea < required_ea"))
    ea = dict(sql(db, "SELECT item_code, box_qty FROM items"))
    piston = short[("WO-24117", "BRK-PIS-2210")]
    assert usable_boxes(db, "KB-30588", "REV-C", "MAIN", False) * ea["KB-30588"] >= piston
    assert usable_boxes(db, "KB-30588", "REV-C", "MAIN", True) * ea["KB-30588"] < piston
    assert usable_boxes(db, "KB-30588", "REV-C", "ANNEX", True) > 0
    bracket = sql(db, "SELECT rev, SUM(qty_boxes) FROM lots WHERE item_code = 'KB-30417' GROUP BY rev")
    assert sum(q for _, q in bracket) * ea["KB-30417"] > short[("WO-24118", "BRK-CAL-1042")] > dict(bracket)["REV-B"] * 12


def patched_copy(tmp_path, *patches):
    """Plant B folder plus config, with the given patches applied by git (as demo/live_update.sh does)."""
    work = tmp_path / "copy"
    shutil.copytree(APP_DIR, work / "systems" / "plant-b-inventory", ignore=shutil.ignore_patterns("__pycache__", ".synapse"))
    shutil.copytree(ROOT / "config", work / "config")
    for patch in patches:
        for args in (["--check"], []):
            subprocess.run(["git", "apply", *args, str(patch)], cwd=work, env=clean_git_env(), check=True)
    return work / "systems" / "plant-b-inventory"


def test_inbound_patch_brings_its_route_and_its_data(tmp_path, monkeypatch):
    folder = patched_copy(tmp_path, INBOUND)
    db = seed.build(folder / "seed.sql", tmp_path / "patched.sqlite")
    monkeypatch.setenv("PLANT_B_DB", str(db))
    patched = load_app(folder / "app.py", "plant_b_app_inbound")
    have = routes(patched)
    for entry in ENDPOINTS["exposed"] + UPDATES["inbound"]["endpoints"] + ENDPOINTS["not_exposed"]:
        assert has_route(have, entry), entry
    client = TestClient(patched)
    rows = sql(db, "SELECT item_code, asn_no, qty_boxes, eta, status FROM inbound_shipments")
    assert rows, "the patch must bring inbound shipments with it"
    for item in {r[0] for r in rows}:
        body = client.get(f"/api/items/{item}/inbound").json()
        assert body["uom"] == "BX"
        got = [(s["asnNo"], s["qtyBoxes"], s["eta"], s["status"]) for s in body["shipments"]]
        assert sorted(got) == sorted(r[1:] for r in rows if r[0] == item)
        assert [s["eta"] for s in body["shipments"]] == sorted(s["eta"] for s in body["shipments"])
    items_without = sql(db, "SELECT item_code FROM items WHERE item_code NOT IN (SELECT item_code FROM inbound_shipments)")
    assert client.get(f"/api/items/{items_without[0][0]}/inbound").json()["shipments"] == []
    assert client.get("/api/items/NOPE/inbound").status_code == 404


def test_inbound_patch_leaves_the_committed_plant_alone(tmp_path):
    folder = patched_copy(tmp_path, INBOUND)
    for name in ("app.py", "seed.sql"):
        assert (folder / name).read_text() != (APP_DIR / name).read_text()
    assert "inbound_shipments" not in (APP_DIR / "seed.sql").read_text()
    assert "/inbound" not in (APP_DIR / "app.py").read_text()


def test_both_update_patches_apply_together(tmp_path):
    folder = patched_copy(tmp_path, PATCH, INBOUND)
    have = routes(load_app(folder / "app.py", "plant_b_app_both"))
    for entry in UPDATE_ENDPOINTS:
        assert has_route(have, entry), entry
