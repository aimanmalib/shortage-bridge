"""Video (pakej juri v2): the voice script only states numbers found in the recorded evidence, every scene has its picture,
and the timings file matches the script. No browser, no network, no rendering: the film is built by the house video tool."""
from __future__ import annotations

import json
import re

from plant_b_fixture import ROOT

VIDEO = ROOT / "video"
NUM = re.compile(r"\d+(?:[.:,]\d+)?")


def load(name: str) -> dict:
    return json.loads((VIDEO / name).read_text(encoding="utf-8"))


def source_numbers() -> set[str]:
    texts = []
    for pattern in load("sumber.json")["sumber"]:
        found = sorted(ROOT.glob(pattern))
        assert found, f"no file for {pattern}"
        texts.append(found[0].read_text(encoding="utf-8"))
    return set(NUM.findall("\n".join(texts)))


def untraced(lines: list[dict], known: set[str]) -> list[tuple[str, str]]:
    return [(b["id"], n) for b in lines for n in NUM.findall(b["sari"]) if n not in known]


def source_text() -> str:
    return "\n".join(sorted(ROOT.glob(p))[0].read_text(encoding="utf-8") for p in load("sumber.json")["sumber"])


def unmatched_counts(lines: list[dict], text: str) -> list[tuple[str, str]]:
    """'38 of 40' must appear as such in the evidence: '38 of 40', '38/40', or a table row '| 40 | 38 |' (runs | correct)."""
    out = []
    for b in lines:
        for part, whole in re.findall(r"(\d+) of (\d+)", b["sari"]):
            if not any(form in text for form in (f"{part} of {whole}", f"{part}/{whole}", f"| {whole} | {part} |")):
                out.append((b["id"], f"{part} of {whole}"))
    return out


def test_every_spoken_number_is_in_the_evidence():
    lines = load("skrip.json")["baris"]
    assert untraced(lines, source_numbers()) == []
    assert unmatched_counts(lines, source_text()) == []


def test_a_wrong_count_with_real_numbers_is_caught():
    lines = [{"id": "x", "sari": "39 of 40 runs right"}]
    assert unmatched_counts(lines, source_text()) == [("x", "39 of 40")]


def test_a_made_up_number_is_caught():
    lines = [{"id": "x", "sari": "7319 of 40 runs right"}]
    assert untraced(lines, source_numbers()) == [("x", "7319")]


def test_timings_follow_the_script_and_every_scene_has_a_picture():
    ids = [b["id"] for b in load("skrip.json")["baris"]]
    filem = load("filem.json")
    assert [s["id"] for s in filem["suara"]] == ids
    starts = [s["mula"] for s in filem["suara"]]
    assert starts == sorted(starts) and starts[-1] < filem["tempoh"] <= 180
    for sid in ids:
        if sid != "tutup":
            assert (VIDEO / "assets" / f"{sid}.png").is_file(), sid
            assert f"{{{{t_{sid}}}}}" in (VIDEO / "index.tmpl").read_text(encoding="utf-8")
            assert f"t_{sid}" in filem["teks"], sid


def test_film_opens_on_the_voice_and_ends_shortly_after_it():
    """House check V7: the problem is heard from the first second, no silent title card, and the closing card holds
    only a few seconds after the last line (the first cut opened with 3.7 s and closed with 7.9 s of silence)."""
    filem = load("filem.json")
    first, last = filem["suara"][0], filem["suara"][-1]
    assert first["id"] == "buka" and first["mula"] <= 1.0
    assert 0 < filem["tempoh"] - (last["mula"] + last["panjang"]) <= 3.0
    tmpl = (VIDEO / "index.tmpl").read_text(encoding="utf-8")
    assert "s-intro" not in tmpl and 'id="s-buka" class="clip scene shot" data-start="0.0"' in tmpl


def test_closing_card_declares_the_cloned_voice():
    assert "AI clone" in load("filem.json")["teks"]["label_ai"]


def test_measured_page_matches_the_recorded_build():
    jana, heard = load("JANA.json"), load("transkrip.json")
    page = (ROOT / "docs" / "MEASURED.md").read_text(encoding="utf-8")
    assert jana["suara"]["penjana"] == "vp" and jana["ukur"]["lulus"]
    for value in (jana["sha256_mp4"], str(jana["bait_mp4"]), str(jana["ukur"]["tempoh_video"]), str(jana["ukur"]["tempoh_audio"]),
                  str(jana["ukur"]["lufs"]), str(jana["ukur"]["puncak_dbtp"]), str(heard["word_match_ratio"]), str(heard["script_words"])):
        assert value in page, value
    assert heard["passed"] and heard["word_match_ratio"] >= heard["pass_ratio"]
