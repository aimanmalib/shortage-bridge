"""JP2: numbers from outside this repository (README "Why this problem is real", deck slide 2) come only from the named
sources in config/sources.toml, every link in that README section is a listed source, and no text claims savings.
No network: the links were fetched once when the sources were added (see `checked`)."""
from __future__ import annotations

import json
import re
import tomllib

from plant_b_fixture import ROOT

NUM = re.compile(r"\d+(?:\.\d+)?")
LINK = re.compile(r"\]\((https?://[^)\s]+)\)")
SECTION = "## Why this problem is real"
SAVINGS = re.compile(r"saves? (you |plants? |manufacturers? )?(USD|\$|money|millions?)|cost savings|we saved", re.I)


def sources() -> list[dict]:
    return tomllib.loads((ROOT / "config" / "sources.toml").read_text(encoding="utf-8"))["source"]


def source_numbers(items: list[dict]) -> set[str]:
    text = "\n".join(str(s.get(k, "")) for s in items for k in ("author", "title", "page", "published", "quote"))
    return set(NUM.findall(text))


def section(readme: str) -> str:
    assert SECTION in readme, "README has no 'Why this problem is real' section"
    return readme.split(SECTION, 1)[1].split("\n## ", 1)[0]


def unsourced(text: str, items: list[dict]) -> set[str]:
    """Numbers in `text` (link targets removed) that no listed source contains."""
    return set(NUM.findall(LINK.sub("", text))) - source_numbers(items)


def unlisted_links(text: str, items: list[dict]) -> set[str]:
    return set(LINK.findall(text)) - {s["url"] for s in items}


def deck_source_lines() -> list[str]:
    deck = json.loads((ROOT / "deck" / "kandungan.json").read_text(encoding="utf-8"))
    authors = {s["author"].split(",")[0] for s in sources()}
    lines = [x for s in deck["slaid"] for x in list(s.get("poin") or []) + list(s.get("kaki") or [])]
    return [x for x in lines if any(a in x for a in authors)]


def test_every_source_has_an_id_url_and_check():
    items = sources()
    assert len({s["id"] for s in items}) == len(items)
    for s in items:
        assert s["url"].startswith("https://") and s["title"] and s["quote"] and s["checked"], s["id"]


def test_readme_section_quotes_only_listed_sources():
    text = section((ROOT / "README.md").read_text(encoding="utf-8"))
    items = sources()
    assert not unsourced(text, items)
    assert not unlisted_links(text, items)
    assert {s["url"] for s in items} <= set(LINK.findall(text)), "every listed source is linked in the section"


def test_deck_names_the_siemens_figure_with_its_page():
    lines = deck_source_lines()
    siemens = next(s for s in sources() if s["id"] == "siemens-tcod-2024")
    assert any(siemens["title"] in x and f"p. {siemens['page']}" in x for x in lines)
    for line in lines:
        assert not unsourced(line, sources()), line


def test_no_public_text_claims_savings():
    for name in ("README.md", "deck/kandungan.json", "docs/submission.md"):
        assert not SAVINGS.search((ROOT / name).read_text(encoding="utf-8")), name


def test_sabotaged_figure_page_or_link_is_caught():
    text = section((ROOT / "README.md").read_text(encoding="utf-8"))
    items = sources()
    assert unsourced(text.replace("USD 2.3 million", "USD 3.2 million"), items) == {"3.2"}
    assert unsourced(text.replace("(page 3)", "(page 7)"), items) == {"7"}

    assert unlisted_links(text + "\n[x](https://example.com/report.pdf)", items) == {"https://example.com/report.pdf"}
    assert SAVINGS.search("This agent saves plants USD 2.3 million.")
    assert not SAVINGS.search("nothing here claims to save that money")


def test_deck_names_the_scenario_post_with_its_date():
    post = next(s for s in sources() if s["id"] == "2bl-post")
    lines = deck_source_lines()
    assert any(post["title"] in x and post["published"] in x for x in lines)
    wrong = next(x for x in lines if post["title"] in x).replace(post["published"], "July 2025")
    assert unsourced(wrong, sources()) == {"2025"}
