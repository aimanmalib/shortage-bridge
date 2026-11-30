"""Recorded-run viewer (PRD §4.7, §16.1-16.2): EN and BM carry the same keys, every key the page and script use exists,
the viewer data is regenerated from runs/ and matches the evaluation verdicts. No network, no model, no browser."""
from __future__ import annotations

import json
import re
import shutil

import pytest

from plant_b_fixture import ROOT
from scripts import build_viewer_data as bvd

VIEWER = ROOT / "viewer"


def locale(lang: str) -> dict:
    return json.loads((VIEWER / "locales" / f"{lang}.json").read_text(encoding="utf-8"))


def used_keys() -> set[str]:
    html = (VIEWER / "index.html").read_text(encoding="utf-8")
    js = (VIEWER / "viewer.js").read_text(encoding="utf-8")
    keys = set(re.findall(r'data-i18n(?:-aria)?="([^"]+)"', html))
    keys |= set(re.findall(r'\bt\("([a-z_]+\.[A-Za-z0-9_]+)"\)', js))
    return keys


def missing(keys: set[str], table: dict) -> set[str]:
    return {k for k in keys if k not in table}


def test_locales_have_the_same_keys():
    en, ms = locale("en"), locale("ms")
    assert set(en) == set(ms)
    assert all(isinstance(v, str) and v.strip() for v in list(en.values()) + list(ms.values()))


def test_every_used_key_exists_in_both_locales():
    keys = used_keys()
    assert len(keys) > 20
    assert missing(keys, locale("en")) == set()
    assert missing(keys, locale("ms")) == set()


def test_dynamic_keys_exist():
    """Keys built at run time: one per question, per answer field and per system."""
    index = json.loads((VIEWER / "data" / "index.json").read_text(encoding="utf-8"))
    dynamic = {f"q.{q['id']}" for q in index["questions"]} | {f"field.{f}" for f in index["fields"]} | {"system.A", "system.B"}
    for lang in ("en", "ms"):
        assert missing(dynamic, locale(lang)) == set()


def test_sabotage_missing_key_is_caught():
    ms = locale("ms")
    ms.pop("runs.title")
    assert missing(used_keys(), ms) == {"runs.title"}


def test_viewer_data_is_fresh():
    assert bvd.main(["--check"]) == 0


def test_viewer_data_shape_and_verdicts():
    files = bvd.build(bvd.load_config())
    index = files["index.json"]
    rows = [json.loads(l) for l in (ROOT / index["final_folder"] / "results.jsonl").read_text().splitlines() if l.strip()]
    assert index["totals"]["runs"] == len(rows)
    assert index["totals"]["passed"] == sum(r["passed"] for r in rows)
    for q in index["questions"]:
        for r in q["runs"]:
            run = files[r["file"]]
            assert run["passed"] == r["passed"]
            assert set(run["fields"]) == set(run["expected"])
            ids = {c["id"] for c in run["calls"]}
            for ev in (run["answer"] or {}).get("evidence", []):
                assert ev["tool_call_id"] in ids or not run["passed"]
    lu = index["live_update"]
    assert len(lu["tools_b_after"]) == len(lu["tools_b_before"]) + 1


def test_sabotage_stale_data_is_caught(tmp_path):
    out = tmp_path / "data"
    shutil.copytree(VIEWER / "data", out)
    first = sorted((out / "runs").glob("*.json"))[0]
    first.write_text(first.read_text(encoding="utf-8").replace('"passed": true', '"passed": false', 1), encoding="utf-8")
    assert bvd.main(["--check", "--out", str(out)]) == 1


def test_sabotage_verdict_mismatch_stops_the_build(monkeypatch):
    real = bvd.score

    def flipped(answer, expected, outputs):
        result = real(answer, expected, outputs)
        result["passed"] = not result["passed"]
        return result

    monkeypatch.setattr(bvd, "score", flipped)
    with pytest.raises(SystemExit):
        bvd.build(bvd.load_config())


def test_viewer_data_has_no_thinking_or_secrets():
    text = "".join(p.read_text(encoding="utf-8") for p in (VIEWER / "data").rglob("*.json"))
    assert '"signature"' not in text
    assert "sk-ant-" not in text


def test_css_reads_tokens_and_avoids_animated_blur():
    css = (VIEWER / "viewer.css").read_text(encoding="utf-8")
    assert "backdrop-filter" not in css
    assert "blur(" not in css
    # Colour literals live only in the token blocks (:root and the dark theme); components use var(--...).
    components = re.sub(r":root[^{]*\{[^}]*\}|@media \(prefers-color-scheme: dark\) \{[^}]*\{[^}]*\}\s*\}", "", css)
    assert re.findall(r"#[0-9a-fA-F]{3,8}\b", components) == []


def test_robots_allows_preview_bots_and_meta_present():
    robots = (VIEWER / "robots.txt").read_text(encoding="utf-8")
    assert "Disallow: /" not in robots and "WhatsApp" in robots
    html = (VIEWER / "index.html").read_text(encoding="utf-8")
    for needle in ('property="og:image"', 'property="og:title"', 'name="twitter:card"', 'name="description"', 'rel="icon"'):
        assert needle in html
