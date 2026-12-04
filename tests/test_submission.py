"""Submission text and kit (P13): every number in docs/submission.md comes from the measured results, and the kit page
shows every form field with its copy button, flags unfilled slots, and takes its look from the viewer. No network."""
from __future__ import annotations

import re

from plant_b_fixture import ROOT
from scripts import submission_kit as kit
from test_video import NUM, unmatched_counts, untraced

SUBMISSION = ROOT / "docs" / "submission.md"
EVIDENCE = [ROOT / "eval" / "results.md", ROOT / "README.md"]
CFG = kit.load_config()


def prose(text: str) -> str:
    """Text a reader sees as claims: no links, code spans or slots (model ids and addresses hold digits that are not counts)."""
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"`[^`]*`", "", text)
    return re.sub(r"\[[^\]]*\]\([^)]*\)", "", text)


def lines(text: str) -> list[dict]:
    return [{"id": str(i), "sari": prose(t)} for i, t in enumerate(text.splitlines(), 1)]


def evidence() -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in EVIDENCE)


def test_every_number_in_the_submission_is_measured():
    text = SUBMISSION.read_text(encoding="utf-8")
    assert untraced(lines(text), set(NUM.findall(evidence()))) == []
    assert unmatched_counts(lines(text), (ROOT / "eval" / "results.md").read_text(encoding="utf-8")) == []


def test_a_wrong_count_in_the_submission_is_caught():
    text = SUBMISSION.read_text(encoding="utf-8")
    part, whole = re.search(r"(\d+) of (\d+)", text).groups()
    wrong = f"{int(part) - 1} of {whole}"
    bad = text.replace(f"{part} of {whole}", wrong, 1)
    results = (ROOT / "eval" / "results.md").read_text(encoding="utf-8")
    assert wrong in bad and wrong not in results and unmatched_counts(lines(bad), results)


def test_fields_follow_the_house_template_and_only_known_slots_remain():
    text = SUBMISSION.read_text(encoding="utf-8")
    names = [f["name"] for f in kit.sections(text, CFG["skip_sections"])]
    for need in ("Project name", "Tagline", "Track / category", "Try it", "About the project", "Limitations"):
        assert need in names
    assert set(kit.slots(text, CFG["slot_pattern"])) <= {"youtube", "borang"}
    assert "<!-- huraian mula -->" in text and "<!-- huraian akhir -->" in text
    assert not re.search(r"\b(TODO|TBD|lorem)\b|\[PEMILIK TULIS\]", text)


def test_unwrap_joins_paragraph_lines_and_keeps_list_items_and_headings():
    src = "### Head\nfirst line\nsecond line\n\n- item one\n  continues\n- item two"
    assert kit.unwrap(src) == "### Head\nfirst line second line\n\n- item one continues\n- item two"


def test_kit_page_has_a_copy_button_per_field_and_flags_slots():
    md = "# Notes\nskip me\n\n## Name\nShortage Bridge\n\n## Video\n<<youtube>> & <b>\n"
    cfg = {**{k: v for k, v in CFG.items() if k != "form"}, "skip_sections": ["Notes"]}  # the fallback without [[form]]
    page = kit.render(cfg, md, ":root{--bg:#000}", "<svg></svg>", "docs/submission.md")
    assert page.count('data-copy="f') == 2 and "skip me" not in page
    assert "&lt;&lt;youtube&gt;&gt; &amp; &lt;b&gt;" in page  # escaped, not markup
    assert page.count('class="field open"') == 1
    assert 'name="robots" content="noindex"' in page
    for word in (CFG[CFG["lang"]]["copy"], CFG[CFG["lang"]]["heading"]):
        assert word in page


def test_kit_takes_tokens_and_fonts_from_the_viewer_and_avoids_glass():
    page = kit.build(CFG)
    css = (ROOT / CFG["tokens_css"]).read_text(encoding="utf-8")
    for token in re.findall(r"(--accent: #[0-9a-f]+;|--bg: #[0-9a-f]+;)", css.split("*, *::before", 1)[0]):
        assert token in page
    assert "data:font/woff2;base64," in page and "assets/fonts" not in page
    assert "backdrop-filter" not in page and "blur(" not in page
    style = kit.STYLE + kit.SCRIPT
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(", style), "colours belong to the viewer tokens"


def test_both_page_languages_have_the_same_keys():
    assert set(CFG["ms"]) == set(CFG["en"])
    assert CFG["lang"] in CFG


def test_the_kit_lists_the_ten_form_fields_in_order_and_links_match_the_viewer():
    import tomllib
    form = CFG["form"]
    assert len(form) == 10 and len({f["label"] for f in form}) == 10
    viewer = tomllib.loads((ROOT / "config" / "viewer.toml").read_text(encoding="utf-8"))
    links = {f["label"]: f.get("value") for f in form}
    assert (viewer["links"]["repo"], viewer["links"]["deck"]) == (
        links["Github Link of Project:"], links["PPT Link (If any):"])
    assert set(kit.slots("\n".join(str(v) for v in links.values() if v), CFG["slot_pattern"])) <= {"youtube"}
    video = links["Demo Video Link (If any):"]
    if not kit.slots(str(video), CFG["slot_pattern"]):  # once uploaded, form and viewer carry the same video link
        assert video == viewer["links"]["video"] and viewer["links"]["video_seconds"] > 0


def test_personal_form_fields_are_never_stored_or_shown():
    raw = (ROOT / "config" / "submission_kit.toml").read_text(encoding="utf-8")
    assert not re.search(r"[\w.+-]+@[\w-]+\.\w+", raw), "no e-mail address in the repository"
    assert not re.search(r"\+?\d[\d -]{8,}\d", raw), "no phone number in the repository"
    private = [f for f in CFG["form"] if f.get("private")]
    assert len(private) == 2 and all("value" not in f for f in private)
    page = kit.render(CFG, "", ":root{--bg:#000}", "<svg></svg>", "config/submission_kit.toml")
    assert page.count('data-copy="f') == 8 and page.count("<textarea") == 8
    assert page.count(kit.html.escape(CFG[CFG["lang"]]["private_note"])) == 2
    # A field is marked open exactly while its value is still a slot (the video link until YouTube exists).
    open_slots = sum(1 for f in CFG["form"] if kit.slots(str(f.get("value", "")), CFG["slot_pattern"]))
    assert page.count('class="field open"') == open_slots


def test_a_private_field_with_a_value_still_shows_nothing():
    cfg = {**CFG, "form": [{"label": "Phone", "value": "secret-value", "private": True}]}
    page = kit.render(cfg, "", ":root{--bg:#000}", "<svg></svg>", "x")
    assert "secret-value" not in page and "<textarea" not in page
