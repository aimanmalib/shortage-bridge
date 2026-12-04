"""The GitHub Actions workflow runs the unit tests and the no-key replay, with no secrets and read-only permissions (JP7)."""
from pathlib import Path

CI = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "ci.yml"


def test_workflow_runs_tests_and_keyless_replay():
    text = CI.read_text(encoding="utf-8")
    assert "python -m pytest tests" in text
    assert "bash demo/run.sh --replay" in text
    assert "bash demo/live_update.sh --replay" in text  # Q1, the recorded update, Q4 (D41)
    assert text.count('ANTHROPIC_API_KEY: ""') == 2


def test_workflow_has_no_secrets_and_reads_only():
    text = CI.read_text(encoding="utf-8")
    assert "secrets." not in text
    assert "contents: read" in text
    assert "write" not in text.split("permissions:", 1)[1].split("jobs:", 1)[0]
    assert "timeout-minutes:" in text


def test_dependabot_opens_no_update_pull_requests_while_judged():
    """Every update entry has open-pull-requests-limit: 0, so no commit lands on the frozen repository (JR5)."""
    import re

    text = (CI.parent.parent / "dependabot.yml").read_text(encoding="utf-8")
    entries = re.findall(r"^ *- *package-ecosystem:", text, re.M)
    limits = re.findall(r"^ *open-pull-requests-limit: *0 *$", text, re.M)
    assert entries and len(entries) == len(limits)
