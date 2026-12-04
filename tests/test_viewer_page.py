"""Viewer page sections added for judges (J7): top bar links from config, touch targets, and the figures in the new texts.
Static checks only; the browser check of the same rules is scripts/viewer_shots.py (touch targets measured in WebKit)."""
from __future__ import annotations

import json
import re
import tomllib

from plant_b_fixture import ROOT

VIEWER = ROOT / "viewer"
TOUCH_PX = 44
# Every control a thumb presses on a phone. The value checked is min-height or height in the rule for that selector.
CONTROLS = (".chip-btn", ".icon-btn", ".mini-btn", ".btn", ".qtab", ".run", ".cite", ".bar-link", ".nav a", ".text-link",
            ".mark", ".trace-file a")
NEW_SECTIONS = ("how.", "track.", "limits.")


def css_rules(css: str) -> dict[str, str]:
    """Selector -> declarations, for single-selector rules at any nesting level."""
    rules: dict[str, str] = {}
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        for one in sel.split(","):
            rules.setdefault(one.strip(), "")
            rules[one.strip()] += body
    return rules


def target_px(rules: dict[str, str], selector: str) -> int:
    body = rules.get(selector, "")
    sizes = [int(v) for v in re.findall(r"(?:^|[;\s])(?:min-height|height)\s*:\s*(\d+)px", body)]
    return max(sizes, default=0)


def small_targets(css: str) -> list[str]:
    rules = css_rules(css)
    return [s for s in CONTROLS if target_px(rules, s) < TOUCH_PX]


def test_every_control_is_at_least_44px():
    assert small_targets((VIEWER / "viewer.css").read_text(encoding="utf-8")) == []


def test_sabotage_small_citation_chip_is_caught():
    css = (VIEWER / "viewer.css").read_text(encoding="utf-8").replace("min-height: 44px; min-width: 44px; padding: 0 10px",
                                                                      "min-height: 28px; min-width: 44px; padding: 0 10px")
    assert small_targets(css) == [".cite"]


def test_top_bar_links_come_from_config():
    links = tomllib.loads((ROOT / "config" / "viewer.toml").read_text(encoding="utf-8"))["links"]
    index = json.loads((VIEWER / "data" / "index.json").read_text(encoding="utf-8"))
    assert index["links"] == links
    html = (VIEWER / "index.html").read_text(encoding="utf-8")
    bar = re.search(r'<nav class="topbar".*?</nav>', html, re.S).group(0)
    assert re.findall(r'data-link="(\w+)"', bar) == ["ask", "video", "deck", "repo"]
    assert links["ask"] in ("", "https://shortage-bridge.sasateguh.com/ask")  # "" hides the link when asking is taken down
    # The video link starts hidden; the page shows it only when config gives a URL, so there is never a dead link.
    assert re.search(r'data-link="video"[^>]*\bhidden\b', bar)
    assert links["repo"].startswith("https://") and links["deck"] == "https://shortage-bridge.sasateguh.com/deck.pdf"


def test_page_has_the_judge_sections():
    html = (VIEWER / "index.html").read_text(encoding="utf-8")
    for section in ("how", "runs", "update", "numbers", "track", "limits"):
        assert f'id="{section}"' in html


def figures(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:\.\d+)*", text))


def test_figures_in_new_sections_come_from_readme_or_results():
    sources = figures((ROOT / "README.md").read_text(encoding="utf-8")) | figures(
        (ROOT / "eval" / "results.md").read_text(encoding="utf-8"))
    for lang in ("en", "ms"):
        table = json.loads((VIEWER / "locales" / f"{lang}.json").read_text(encoding="utf-8"))
        texts = [v for k, v in table.items() if k.startswith(NEW_SECTIONS)]
        assert len(texts) > 20
        stray = set().union(*(figures(v) for v in texts)) - sources
        assert stray == set(), (lang, stray)


def test_no_first_or_only_claims():
    for lang in ("en", "ms"):
        text = (VIEWER / "locales" / f"{lang}.json").read_text(encoding="utf-8").lower()
        for word in ("first-ever", "the only", "the first copilot", "satu-satunya", "yang pertama"):
            assert word not in text


def test_phone_hero_puts_the_replay_above_the_long_paragraph():
    """JP9: at 600 px and below the replay frame is ordered before the lede, so the product is on the first screen.
    The browser measurement of the same rule is scripts/viewer_shots.py ([shots] frame_top_max)."""
    css = (VIEWER / "viewer.css").read_text(encoding="utf-8")
    m = re.search(r"@media \(max-width: 600px\) \{(.*?)\n\}", css, re.S)
    assert m, "no 600 px phone block"
    rules = css_rules(m.group(1) + "}")
    assert "display: contents" in rules.get(".hero-copy", "")
    order = {s: int(re.search(r"order:\s*(-?\d+)", rules.get(s, "order: 99")).group(1)) for s in (".hero .kinetic", ".hero .frame", ".hero .lede")}
    assert order[".hero .kinetic"] < order[".hero .frame"] < order[".hero .lede"]
    cfg = tomllib.loads((ROOT / "config" / "viewer.toml").read_text(encoding="utf-8"))
    assert 0 < cfg["shots"]["frame_top_max"] <= 1
