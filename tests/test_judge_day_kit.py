"""Judge-day kit (J8): config/judge_day.toml -> scripts/judge_day_kit.py. No network, no model."""
from __future__ import annotations

import json
import re

import pytest

from plant_b_fixture import ROOT
from scripts import judge_day_kit as kit

CFG = kit.load_config()
FIGURE = re.compile(r"\d+(?:[.,/]\d+)*")


def figures(text: str) -> set[str]:
    return set(FIGURE.findall(text))


def sources() -> set[str]:
    found = figures((ROOT / "README.md").read_text(encoding="utf-8"))
    found |= figures((ROOT / "eval" / "results.md").read_text(encoding="utf-8"))
    for path in sorted((ROOT / "viewer" / "data").rglob("*.json")):
        found |= figures(path.read_text(encoding="utf-8"))
    return found


def spoken_text(cfg: dict) -> str:
    """What the author says to the judges: the opening and every answer (dates and times in the schedule excluded)."""
    return "\n".join([cfg["opening"], *(f["q"] + " " + f["say"] + " " + f["ms"] for f in cfg["faq"])])


def test_both_languages_have_the_same_keys_and_list_lengths():
    ms, en = CFG["ms"], CFG["en"]
    assert set(ms) == set(en)
    for key, value in ms.items():
        if isinstance(value, list):
            assert len(value) == len(en[key]), key
    assert len(ms["fallback"]) == 4  # replay, viewer, video, reset: render() lays them out in that order


def test_thirteen_likely_questions_each_with_an_answer_and_its_meaning():
    assert len(CFG["faq"]) == 13
    for item in CFG["faq"]:
        assert item["q"].strip() and item["say"].strip() and item["ms"].strip()


def test_every_figure_the_author_says_comes_from_the_repository():
    stray = figures(spoken_text(CFG)) - sources()
    assert stray == set()


def test_a_figure_that_is_not_measured_is_caught():
    cfg = dict(CFG, opening=CFG["opening"].replace("all 40 passed", "all 39.25 passed"))
    assert "39.25" in figures(spoken_text(cfg)) - sources()


def test_the_pass_count_in_the_opening_follows_results_md():
    results = (ROOT / "eval" / "results.md").read_text(encoding="utf-8")
    row = re.search(r"^\| All \| (\d+) \| (\d+) \|", results, re.M)
    runs, passed = row.groups()
    assert f"checked {runs} runs" in CFG["opening"]
    assert (f"all {passed} passed" if runs == passed else f"{passed} passed") in CFG["opening"]


def test_commands_on_the_page_exist_in_the_repository():
    for key in ("command", "check_command", "replay_command", "reset_command"):
        script = CFG[key].split()[1]
        assert (ROOT / script).is_file(), CFG[key]


def test_no_first_or_only_claims_and_no_hand_written_code_claim():
    text = json.dumps(CFG, ensure_ascii=False).lower()
    for phrase in ("first-ever", "the only", "satu-satunya", "yang pertama", "i wrote the code", "i chose the idea"):
        assert phrase not in text


@pytest.fixture(scope="module")
def page() -> str:
    return kit.build(CFG)


def test_page_is_self_contained_and_bilingual(page):
    assert "http://" not in page.replace("http://www.w3.org/2000/svg", "")
    assert not re.search(r'(?:src|href)="https?://(?!shortage-bridge\.sasateguh\.com)', page)
    assert page.count('data-l="ms"') == page.count('data-l="en"') > 5
    for item in CFG["faq"]:
        assert kit.e(item["q"]) in page
    assert 'data-lang="ms"' in page and "data:image/png;base64," in page


def test_reading_time_is_rounded_up_to_five_seconds():
    assert kit.speaking_seconds("word " * 130, 130) == 60
    assert kit.speaking_seconds("word " * 131, 130) == 65


def test_every_button_on_the_page_is_at_least_44px():
    for selector in (".switch button", ".cmd button", "summary"):
        rule = re.search(re.escape(selector) + r"\{([^}]*)\}", kit.STYLE).group(1)
        size = int(re.search(r"min-height:(\d+)px", rule).group(1))
        assert size >= 44, selector
