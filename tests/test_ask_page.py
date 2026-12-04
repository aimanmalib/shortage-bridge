"""Ask it live, the page and its deploy files (viewer/ask.*, deploy/ask/, D42): both languages complete, every word the
page uses exists, thumbs can press every control, nothing is blurred, and no key can reach the image. Static checks only;
the browser check of the same rules is scripts/ask_shots.py (WebKit as iPhone 13, Chromium at 1440 px)."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

from test_deploy import stage_mod
from test_viewer_page import TOUCH_PX, css_rules, target_px

ROOT = Path(__file__).resolve().parents[1]
VIEWER, DEPLOY = ROOT / "viewer", ROOT / "deploy"
CFG = tomllib.loads((ROOT / "config" / "ask.toml").read_text(encoding="utf-8"))
# What a thumb presses on the ask page; sizes come from ask.css, or from viewer.css for the shared controls.
CONTROLS = (".ask-btn", ".own-clock", ".lcall summary", ".status", ".lane-head", ".qtab", ".cite", ".chip-btn", ".icon-btn",
            ".text-link", ".mark", ".nav a")
REFUSALS = ("closed", "budget", "day", "visitor", "busy", "question", "network")


def words(lang: str) -> dict:
    table = json.loads((VIEWER / "locales" / f"{lang}.json").read_text(encoding="utf-8"))
    table.update(json.loads((VIEWER / "locales" / f"ask.{lang}.json").read_text(encoding="utf-8")))
    return table


def used_keys() -> set[str]:
    html = (VIEWER / "ask.html").read_text(encoding="utf-8")
    js = (VIEWER / "ask.js").read_text(encoding="utf-8")
    keys = set(re.findall(r'data-i18n(?:-aria)?="([^"]+)"', html)) | set(re.findall(r'"((?:ask|runs|nav)\.[a-z_]+)"', js))
    keys |= {f"ask.refused_{r}" for r in REFUSALS} | {f"ask.group_{g}" for g in ("frozen", "heldout")}
    keys |= {f"ask.verdict_{k}{tail}" for k in ("pass", "fail", "none", "unscored") for tail in ("", "_note")}
    keys |= {"ask.st_failed_timeout", "ask.st_failed_cost", "ask.st_failed_error", "ask.st_done_unpriced", "system.A", "system.B"}
    return {k for k in keys if not k.endswith("_")}  # "ask.refused_" + reason and friends are listed above


def small_targets(css: str) -> list[str]:
    rules = css_rules(css)
    return [s for s in CONTROLS if target_px(rules, s) < TOUCH_PX]


def page_css() -> str:
    return (VIEWER / "viewer.css").read_text(encoding="utf-8") + (VIEWER / "ask.css").read_text(encoding="utf-8")


def test_both_languages_carry_the_same_words_and_placeholders():
    en = json.loads((VIEWER / "locales" / "ask.en.json").read_text(encoding="utf-8"))
    ms = json.loads((VIEWER / "locales" / "ask.ms.json").read_text(encoding="utf-8"))
    assert set(en) == set(ms) and len(en) > 50
    for key, text in en.items():
        assert text.strip() and ms[key].strip(), key
        assert sorted(re.findall(r"\{(\w+)\}", text)) == sorted(re.findall(r"\{(\w+)\}", ms[key])), key


def test_every_word_the_page_uses_exists_in_both_languages():
    keys = used_keys()
    assert len(keys) > 60
    for lang in ("en", "ms"):
        table = words(lang)
        assert {k for k in keys if k not in table} == set(), lang


def test_sabotage_a_missing_word_is_caught():
    table = words("ms")
    table.pop("ask.refused_budget")
    assert {k for k in used_keys() if k not in table} == {"ask.refused_budget"}


def test_the_page_has_words_for_every_reason_the_service_gives():
    source = (DEPLOY / "ask" / "runs.py").read_text(encoding="utf-8") + (DEPLOY / "ask" / "limits.py").read_text(encoding="utf-8")
    given = set(re.findall(r'Refusal\("(\w+)"', source))
    assert given == set(REFUSALS) - {"network"}
    failed = set(re.findall(r'"type": "failed", "reason": "(\w+)"', source))
    assert failed == {"error"} and 'run.stopped = "timeout"' in source and 'run.stopped = "cost"' in source


def test_every_control_is_at_least_44px_and_a_small_one_is_caught():
    assert small_targets(page_css()) == []
    shrunk = page_css().replace("min-height: 52px; padding: 0 calc(var(--u) * 4)", "min-height: 36px; padding: 0 calc(var(--u) * 4)")
    assert small_targets(shrunk) == [".ask-btn"]


def test_no_blur_or_backdrop_filter_and_motion_can_be_turned_off():
    css = (VIEWER / "ask.css").read_text(encoding="utf-8")
    assert "backdrop-filter" not in css and "blur(" not in css
    assert "prefers-reduced-motion: reduce" in css
    assert re.search(r"\.own textarea \{[^}]*font: 400 1\.0625rem", css)  # 17 px: iOS does not zoom the page on focus


def test_the_page_is_staged_with_versioned_css_and_js_and_served_at_ask():
    html = (VIEWER / "ask.html").read_text(encoding="utf-8")
    staged = stage_mod.version_links(html, VIEWER)
    for name in ("viewer.css", "ask.css", "ask.js"):
        assert re.search(rf'"{re.escape(name)}\?v=[0-9a-f]{{10}}"', staged), name
    nginx = (DEPLOY / "nginx.conf").read_text(encoding="utf-8")
    block = re.search(r"location = /ask \{(.*?)\}", nginx, re.S).group(1)
    assert "try_files /ask.html =404" in block and "no-cache, no-transform" in block and "headers.conf" in block
    assert 'get /ask | grep -q "ask.css?v="' in (DEPLOY / "deploy.sh").read_text(encoding="utf-8")
    assert "<title>Shortage Bridge: ask it live</title>" in html  # deploy/ask/check.sh looks for this title


def test_the_route_sends_only_the_api_to_the_service_on_the_configured_port():
    route = (DEPLOY / "shortage-bridge-ask.traefik.yaml").read_text(encoding="utf-8")
    viewer_route = (DEPLOY / "shortage-bridge.traefik.yaml").read_text(encoding="utf-8")
    host = re.search(r"Host\(`([^`]+)`\)", viewer_route).group(1)
    assert f"Host(`{host}`) && PathPrefix(`/api/ask/`)" in route
    assert f"http://shortage-bridge-ask:{CFG['service']['port']}" in route
    assert "shortage-bridge-ask" not in viewer_route  # the viewer's own route file is unchanged
    assert all(path.startswith("/api/ask/") for path in re.findall(r'@app\.(?:get|post)\("([^"]+)"',
               (DEPLOY / "ask" / "app.py").read_text(encoding="utf-8")) if path != "/ask")


def test_no_key_reaches_the_image_and_the_container_is_capped():
    docker = (DEPLOY / "ask" / "Dockerfile").read_text(encoding="utf-8")
    assert "ANTHROPIC" not in docker and "USER 1000:1000" in docker and ".env" not in docker.replace("No .env", "")
    ignore = (DEPLOY / "ask" / "dockerignore").read_text(encoding="utf-8").splitlines()
    assert {".env", ".env.*", "state/"} <= set(ignore)
    script = (DEPLOY / "ask" / "deploy.sh").read_text(encoding="utf-8")
    assert 'bina-imej.sh" -t' in script and not re.search(r"^\s*docker build", script, re.M)
    assert "-e ANTHROPIC_API_KEY \\" in script and "--env-file" not in script  # by name: the value is not on a command line
    assert 'CPUS="${SB_ASK_CPUS:-1}"' in script and "--memory" in script and "--read-only" in script
    assert 'MIN_FREE_GB="${MIN_FREE_GB:-20}"' in script and "git archive HEAD" in script
    for word in ("--undur", "--buang", "--status"):
        assert word in script
    check = (DEPLOY / "ask" / "check.sh").read_text(encoding="utf-8")
    assert "/api/ask/runs" not in check  # the scheduled check never asks a question
    assert "/api/ask/health" in check and "notify.sh" in check


def test_the_scenario_clock_and_question_list_follow_the_question_files():
    frozen = tomllib.loads((ROOT / "eval" / "questions.toml").read_text(encoding="utf-8"))
    held = tomllib.loads((ROOT / "eval" / "heldout.toml").read_text(encoding="utf-8"))
    known = {k for k, v in {**frozen, **held}.items() if isinstance(v, dict)}
    assert set(CFG["questions"]["ids"]) <= known
    day, clock = frozen["Q1"]["now"].split("T")
    assert CFG["questions"]["scenario_prefix"] == f"It is {day} {clock[:5]} ({clock[8:]}) at plant A."
    assert CFG["service"]["recorded_runs_url"].startswith("https://shortage-bridge.sasateguh.com/")


def test_public_texts_quote_the_configured_limits_and_link_the_page():
    lim = CFG["limits"]
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    section = readme.split("\n## Ask it live\n", 1)[1].split("\n## ", 1)[0]
    assert f"{lim['per_ip_per_hour']} questions an hour" in section and f"{lim['per_day']} a day" in section
    assert f"USD {lim['usd_total']:g} of model spend" in section and f"{lim['keep_runs_hours']} hours" in section
    for name in ("README.md", "docs/submission.md"):
        assert "https://shortage-bridge.sasateguh.com/ask" in (ROOT / name).read_text(encoding="utf-8"), name
    links = tomllib.loads((ROOT / "config" / "viewer.toml").read_text(encoding="utf-8"))["links"]
    assert links["ask"] == "https://shortage-bridge.sasateguh.com/ask"
    kit = (ROOT / "config" / "judge_day.toml").read_text(encoding="utf-8")
    assert f"{lim['per_ip_per_hour']} questions an hour per visitor" in kit


def test_both_deploy_scripts_share_one_set_of_swap_and_rollback_functions():
    lib = (DEPLOY / "lib.sh").read_text(encoding="utf-8")
    for name in ("fail", "step", "label", "hold", "wait_healthy", "release", "rollback", "free_disk_or_fail", "ours_or_fail"):
        assert re.search(rf"^{name}\(\) \{{", lib, re.M), name
    assert "prune" not in lib.replace("never a prune", "").replace("host pruning", "")
    for script in (DEPLOY / "deploy.sh", DEPLOY / "ask" / "deploy.sh"):
        text = script.read_text(encoding="utf-8")
        assert "source deploy/lib.sh" in text and 'release "$tag"' in text and "--undur) rollback ;;" in text, script.name
        assert not re.search(r"^(hold|wait_healthy|release|rollback)\(\)", text, re.M), script.name


def test_review_fixes_in_the_route_the_static_server_and_the_page():
    route = (DEPLOY / "shortage-bridge-ask.traefik.yaml").read_text(encoding="utf-8")
    assert "middlewares: [shortage-bridge-ask-small-body]" in route and "maxRequestBodyBytes: 16384" in route
    nginx = (DEPLOY / "nginx.conf").read_text(encoding="utf-8")
    assert "absolute_redirect off;" in nginx
    assert "return 301 /ask;" in re.search(r"location = /ask/ \{(.*?)\}", nginx, re.S).group(1)
    js = (VIEWER / "ask.js").read_text(encoding="utf-8")
    assert 'sessionStorage.setItem("sb-ask-run"' in js and "run.end.error" in js and "b.disabled = S.busy" in js
    assert "innerHTML" not in js.replace("s.innerHTML = ok", "")  # the one use is the fixed check or cross mark


HEALTHY = '{"ok":true,"open":true,"budget":true,"day":41,"spent_share":0.12,"failing":false}'


@pytest.mark.parametrize("health, word", [
    (HEALTHY, None),
    ('{"ok":true,"open":true}', None),                                            # the service before these fields existed
    (HEALTHY.replace('"budget":true', '"budget":false'), "used up"),
    (HEALTHY.replace('"day":41', '"day":0'), "question limit"),
    (HEALTHY.replace('"spent_share":0.12', '"spent_share":0.74'), "0.74 of the model budget"),
    (HEALTHY.replace('"failing":false', '"failing":true'), "ended on an error"),
    (HEALTHY.replace('"open":true', '"open":false'), "asking is closed"),
    (HEALTHY.replace('"ok":true', '"ok":false'), "worker stopped"),
    ("", "does not answer"),
])
def test_the_scheduled_check_is_quiet_when_well_and_says_what_to_do_when_not(tmp_path, health, word):
    """deploy/ask/check.sh with a stand-in curl, docker and notifier: no network, nothing restarted, nothing sent."""
    root = tmp_path / "repo"
    (root / "deploy" / "ask").mkdir(parents=True)
    shutil.copy(DEPLOY / "ask" / "check.sh", root / "deploy" / "ask" / "check.sh")
    fake = tmp_path / "bin"
    fake.mkdir()
    (tmp_path / "health.json").write_text(health)
    (fake / "curl").write_text('#!/bin/sh\nfor a in "$@"; do last="$a"; done\ncase "$last" in\n'
                               '  */api/ask/health) [ -s "$FAKE/health.json" ] || exit 22; cat "$FAKE/health.json" ;;\n'
                               '  *) echo "<title>Shortage Bridge: ask it live</title>" ;;\nesac\n')
    (fake / "docker").write_text('#!/bin/sh\necho "$@" >> "$FAKE/docker.log"\n')
    (fake / "sleep").write_text("#!/bin/sh\nexit 0\n")
    (fake / "notify").write_text('#!/bin/sh\nprintf "%s|%s\\n" "$2" "$1" >> "$FAKE/sent.log"\n')
    for tool in fake.iterdir():
        tool.chmod(0o755)
    env = {"PATH": f"{fake}:/usr/bin:/bin", "HOME": str(tmp_path), "FAKE": str(tmp_path), "NOTIFY": str(fake / "notify")}
    for _ in range(2):  # the second run must not repeat the message
        done = subprocess.run(["bash", str(root / "deploy" / "ask" / "check.sh")], env=env, capture_output=True, text=True, timeout=60)
        assert done.returncode == 0, done.stderr
    sent = (tmp_path / "sent.log").read_text().splitlines() if (tmp_path / "sent.log").exists() else []
    if word is None:
        assert sent == [] and not (tmp_path / "docker.log").exists()
    else:
        assert len(sent) == 1 and sent[0].startswith("warn|") and word in sent[0], sent
        assert (tmp_path / "docker.log").exists() == (word in ("worker stopped", "does not answer"))
