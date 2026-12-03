"""J2: public texts state who did what and what the Q4 misses were (docs/02-DECISIONS.md D21)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ["README.md", "AI_USAGE.md", "docs/submission.md", "deck/kandungan.json"]
OLD = ["chose the idea", "approved the requirements", "approved the product requirements", "got the excluded lots wrong",
       "the excluded lots differed"]


def read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def test_old_claims_are_gone():
    for name in PUBLIC:
        text = read(name).lower()
        for phrase in OLD:
            assert phrase not in text, f"{name}: {phrase!r}"


def test_readme_maps_the_post_before_the_judge_steps():
    text = read("README.md")
    assert text.index("## From the post to the build") < text.index("## Judges in 2 minutes")
    assert "https://2ndbrainlabs.ai/blog/the-part-was-on-a-shelf" in text
    assert "not affiliated with 2nd Brain Labs" in text


# JQ1 (D38): the AI statement is the minimum true facts; the build story is not told in public texts.
REMOVED = ["without a person", "did not write this code by hand", "proposed the idea", "standing rule"]


def test_ai_statement_is_the_minimum_facts():
    for name in PUBLIC:
        text = read(name).lower()
        for phrase in REMOVED:
            assert phrase not in text, f"{name}: {phrase!r}"


def test_field_notes_exist_and_are_linked():
    notes = read("docs/SYNAPSE-FIELD-NOTES.md")
    assert "Reproduce" in notes and "not filed" in notes
    assert "docs/SYNAPSE-FIELD-NOTES.md" in read("README.md")
