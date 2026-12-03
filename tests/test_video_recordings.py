"""Video v2 (D25): real terminal recordings, wide panels, short pauses, subtitles. No browser, no network, no rendering."""
from __future__ import annotations

import importlib.util
import json

from plant_b_fixture import ROOT

VIDEO = ROOT / "video"


def module(name: str):
    spec = importlib.util.spec_from_file_location(f"video_{name}", VIDEO / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load(name: str) -> dict:
    return json.loads((VIDEO / name).read_text(encoding="utf-8"))


EVENTS = [[0.1, "o", "seeding\r\n"], [0.5, "o", "  plant A  list_items()  3 ms\r\nmore\r\n"],
          [4.0, "o", "{\r\n  \"x\": 1\r\n}\r\nQ1: PASS | correct\r\n"], [5.0, "o", "trace: runs/x\r\n"]]


def test_cut_keeps_the_lines_between_the_markers_and_starts_at_zero():
    cut = module("rakam").cut(EVENTS, "plant A  list_items", "PASS")
    text = "".join(e[2] for e in cut)
    assert cut[0][0] == 0.0 and text.startswith("\x1b[2J\x1b[H  plant A  list_items")
    assert text.endswith("Q1: PASS | correct\r\n") and "seeding" not in text and "trace:" not in text
    assert [e[0] for e in cut] == [0.0, 3.5]


def test_cut_refuses_a_marker_that_is_not_recorded():
    rakam = module("rakam")
    for start, end in (("nowhere", "PASS"), ("plant A", "nowhere")):
        try:
            rakam.cut(EVENTS, start, end)
        except SystemExit:
            continue
        raise AssertionError((start, end))


def test_speed_is_one_when_the_clip_fits_and_rounds_up_otherwise():
    rakam = module("rakam")
    assert rakam.speed_for(5.0, 9.0, 1.5) == 1.0
    assert rakam.speed_for(12.8, 10.75, 1.5) == 1.4  # 12.8 / 9.25 = 1.38 → 1.4: never slower than needed
    teks = {"laju_nyata": "pauses cut to {idle} s", "laju": "pauses cut to {idle} s, then ×{k}"}
    assert rakam.speed_label(1.0, teks, 1.0) == "pauses cut to 1 s"
    assert rakam.speed_label(1.4, teks, 1.0) == "pauses cut to 1 s, then ×1.4"


def test_recordings_are_committed_and_each_clip_scene_states_its_speed():
    filem, clips = load("filem.json"), load("klip.json")
    for name in ("q1", "live"):
        cast = ROOT / "docs" / "media" / f"{name}.cast"
        header = json.loads(cast.read_text(encoding="utf-8").splitlines()[0])
        assert header["version"] == 2 and header["width"] == filem["rakaman"]["cols"]
        assert (ROOT / "docs" / "media" / f"{name}.gif").is_file()
        if "babak" not in filem["rakaman"][name]:  # README GIF only; the film shows it through video/panel.py
            continue
        scene = filem["rakaman"][name]["babak"]
        assert clips[scene]["rakaman"] == f"docs/media/{name}.cast"
        assert filem["teks"][f"laju_{scene}"] == clips[scene]["label"]
        assert (VIDEO / "assets" / f"{scene}.mp4").is_file()
        assert f"{{{{laju_{scene}}}}}" in (VIDEO / "index.tmpl").read_text(encoding="utf-8")


def test_panels_fill_most_of_the_frame_and_pauses_are_short():
    widths = load("lebar.json")
    assert widths["min"] >= 0.8 and min(widths["lebar"].values()) == widths["min"]
    assert load("filem.json")["rentak"]["selepas_baris"] <= 1.5


def test_closing_card_names_the_deck():
    tmpl = (VIDEO / "index.tmpl").read_text(encoding="utf-8")
    assert "{{dek}}" in tmpl and "deck" in load("filem.json")["teks"]["dek"].lower()


def test_srt_is_the_burned_captions():
    srt = module("srt")
    page = ('<div id="cap-a-0" class="clip cap" data-start="0.25" data-duration="2.63" data-track-index="30"><span>Line 2 '
            '&amp; more</span></div><div id="cap-a-1" class="clip cap" data-start="62.5" data-duration="1.0"><span>B</span></div>')
    items = srt.cards(page)
    assert items == [(0.25, 2.88, "Line 2 & more"), (62.5, 63.5, "B")]
    assert srt.srt(items) == "1\n00:00:00,250 --> 00:00:02,880\nLine 2 & more\n\n2\n00:01:02,500 --> 00:01:03,500\nB\n"


def test_committed_srt_matches_the_built_page():
    srt = module("srt")
    built = srt.cards((VIDEO / "index.html").read_text(encoding="utf-8"))
    assert built and (VIDEO / "demo.srt").read_text(encoding="utf-8") == srt.srt(built)


def test_silence_summary_separates_the_closing_card():
    senyap = module("senyap")
    log = "silence_start: 8.1\nsilence_end: 9.3 | silence_duration: 1.2\nsilence_start: 112.0\n"
    spans = senyap.silences(log, 114.2)
    assert spans == [(8.1, 9.3), (112.0, 114.2)]
    s = senyap.summary(spans, 114.2)
    assert s["longest_between_lines_s"] == 1.2 and s["closing_s"] == 2.2 and s["total_s"] == 3.4


def test_measured_page_reports_the_silences_and_panel_width():
    page = (ROOT / "docs" / "MEASURED.md").read_text(encoding="utf-8")
    quiet, widths = load("senyap.json"), load("lebar.json")
    assert quiet["longest_between_lines_s"] <= 1.5
    for value in (quiet["longest_between_lines_s"], quiet["total_s"], quiet["closing_s"]):
        assert f"{value} s" in page, value
    assert f"{round(quiet['share'] * 100)} %" in page
    assert f"{round(widths['min'] * 100)} %" in page


def test_transcript_compares_small_numbers_as_digits_and_keeps_the_plain_ratio():
    s = module("transkrip").score("Two plants, one answer.", "2 plans, 1 answer")
    assert s["plain_ratio"] == 0.0 + round(1 / 4, 3) and s["word_match_ratio"] == 0.75
    assert s["script_words"] == 4 and not s["passed"]
