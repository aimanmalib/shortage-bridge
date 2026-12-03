"""JP1 (D32): the live-update scene is shown in real parts — the patch, then the terminal steps 4–6 with the lines the
voice talks about lit up. No browser, no rendering: the generated page and the committed sources are compared."""
from __future__ import annotations

import html
import importlib.util
import json
import re
import sys

import pytest

from plant_b_fixture import ROOT

VIDEO = ROOT / "video"
sys.path.insert(0, str(VIDEO))
spec = importlib.util.spec_from_file_location("video_panel", VIDEO / "panel.py")
panel = importlib.util.module_from_spec(spec)
spec.loader.exec_module(panel)

FILEM = json.loads((VIDEO / "filem.json").read_text(encoding="utf-8"))
TMPL = (VIDEO / "index.tmpl").read_text(encoding="utf-8")


def test_every_row_on_screen_is_a_line_of_the_recording_or_the_patch():
    for sid, parts in FILEM["potong"].items():
        if sid.startswith("_"):
            continue
        for part in parts:
            if part["jenis"] == "gambar":
                continue
            source = panel.source(part)
            joined = "".join(source)
            for text, kind in panel.rows(source, part, FILEM["teks"]):
                if kind == "gap":
                    continue
                assert text in joined, text


def test_the_storyboard_lines_are_lit_and_the_error_box_is_not_shown():
    for needle in ("Extracted 9 endpoint(s)", "Named 5/5 tool(s)", "plant B: 4 -> 5 tools (new: get_item_quality_holds)",
                   "server paths same: True; client config hash same: True", "plant B  get_item_quality_holds(code=KB-30588)",
                   "PASS | correct True | provenance 100.0%", '@router.get("/api/items/{code}/quality-holds")'):
        assert f">{html.escape(needle, quote=False)}</mark>" in TMPL, needle
    assert "Endpoints Not Found" not in TMPL and "build failed" not in TMPL
    assert "then ×" not in json.dumps(FILEM, ensure_ascii=False).replace("then ×{k}", "")


def test_parts_fill_their_scene_exactly():
    voice = {v["id"]: v["mula"] for v in FILEM["suara"]}
    starts = re.findall(r'id="s-([a-z0-9-]+)" class="clip scene[^"]*" data-start="([0-9.]+)" data-duration="([0-9.]+)"', TMPL)
    for sid in ("kemaskini", "selepas"):
        scene = round(voice[sid] - FILEM["rentak"]["mula_suara"], 2)
        parts = [(float(a), float(b)) for name, a, b in starts if name == sid or name.startswith(f"{sid}-")]
        assert parts[0][0] == scene and len(parts) == len(FILEM["potong"][sid])
        for (a, la), (b, _) in zip(parts, parts[1:]):
            assert abs(a + la - b) < 0.011


def test_a_line_that_is_not_recorded_is_refused():
    part = dict(FILEM["potong"]["kemaskini"][1], dari="==== 9. not a step")
    with pytest.raises(ValueError):
        panel.source(part)


def test_too_many_rows_or_misordered_highlights_are_refused():
    part = dict(FILEM["potong"]["kemaskini"][1], baris_maks=5)
    with pytest.raises(ValueError):
        panel.rows(panel.source(part), part, FILEM["teks"])
    with pytest.raises(ValueError):
        panel.reveal_times(10, {3: 2.0, 6: 1.0}, 3.0)


def test_skipped_lines_are_counted_not_hidden():
    lines = ["==== 6. ask", "Q4: ok | x", "{", "  a", "}", "ask-Q4-x: PASS | correct True"]
    part = {"jenis": "terminal", "lajur": 100, "baris_maks": 10,
            "langkau": [{"selepas": "Q4: ok |", "sebelum": ": PASS | correct True"}]}
    rows = panel.rows(lines, part, {"langkau": "⋯ {n} lines"})
    assert rows == [("==== 6. ask", "out"), ("Q4: ok | x", "out"), ("⋯ 3 lines", "gap"),
                    ("ask-Q4-x: PASS | correct True", "out")]


def test_rows_appear_in_order_and_long_lines_wrap_at_the_terminal_width():
    times = panel.reveal_times(5, {2: 1.0}, 3.0)
    assert times == sorted(times) and times[0] == 0.0 and times[2] == 1.0 and times[-1] == 3.0
    rows = panel.rows(["x" * 250], {"jenis": "terminal", "lajur": 100, "baris_maks": 5}, {})
    assert [len(t) for t, _ in rows] == [100, 100, 50]
