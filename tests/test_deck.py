"""Deck (pitch PDF): the content file stays inside the deck rules and the committed PDF is the one the generator recorded.
No browser, no network: the deck is built by the house deck tool, this only checks what was committed."""
from __future__ import annotations

import hashlib
import json
import re

from plant_b_fixture import ROOT

DECK = ROOT / "deck"
NUM = re.compile(r"\d+(?:[.,]\d+)?")
URL = re.compile(r"https://\S+")


def content() -> dict:
    return json.loads((DECK / "kandungan.json").read_text(encoding="utf-8"))


def slide_text(slide: dict) -> str:
    parts = [slide.get(k, "") for k in ("tajuk", "lead", "kapsyen", "kriteria")]
    parts += list(slide.get("poin") or []) + list(slide.get("kaki") or [])
    parts += [x for a in slide.get("angka") or [] for x in (a["nilai"], a["label"])]
    return "\n".join(parts)


def test_slide_count_and_images_exist():
    slides = content()["slaid"]
    assert 1 <= len(slides) <= 12
    for slide in slides:
        if slide.get("gambar"):
            assert not re.match(r"^[a-z]+:", slide["gambar"]), slide["gambar"]
            assert (DECK / slide["gambar"]).is_file(), slide["gambar"]


def test_every_number_comes_from_a_source():
    k = content()
    sources = "\n".join((ROOT / s).read_text(encoding="utf-8") for s in k["sumber"])
    source_numbers = set(NUM.findall(sources))
    for slide in k["slaid"]:
        text = URL.sub("", slide_text(slide))
        missing = set(NUM.findall(text)) - source_numbers
        assert not missing, (slide["tajuk"], missing)


def test_committed_pdf_matches_generator_record():
    record = json.loads((DECK / "JANA.json").read_text(encoding="utf-8"))
    pdf = ROOT / record["pdf"]
    assert hashlib.sha256(pdf.read_bytes()).hexdigest() == record["sha256_pdf"]
    assert record["kandungan"]["sha256"] == hashlib.sha256((DECK / "kandungan.json").read_bytes()).hexdigest()
