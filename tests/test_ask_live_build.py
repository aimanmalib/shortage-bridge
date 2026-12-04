"""Ask it live, the live update built during a run (config/ask.toml [live_update], deploy/ask/live_build.py, D47).

A fake `synapse` stands in for the CLI: it writes a passthrough server with one tool per endpoint it is given, the way
Synapse 0.1.9 does in auto mode (a rebuild lands next to the old server as synapse_auto_server_<n>.py). No network, no Node.
"""
from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import re
import sys
import tomllib
from pathlib import Path

import pytest

from deploy.ask import live_build
from deploy.ask.limits import Limits
from deploy.ask.runs import RunManager
from eval import replay
from eval.run_eval import make_workspace

ROOT = Path(__file__).resolve().parents[1]
CFG = tomllib.loads((ROOT / "config" / "ask.toml").read_text(encoding="utf-8"))

FAKE = '''#!{python}
import os, re, sys
from pathlib import Path
args = sys.argv[1:]
if "--fail" in os.environ.get("FAKE_MODE", ""):
    print("boom"); sys.exit(3)
eps = args[args.index("--endpoints") + 1].split(",")
print("  i    Local codegen on Ollama (local)")
print(f"  scanning {{os.getcwd()}}")
print("  key: " + ("PRESENT" if any("KEY" in k for k in os.environ) else "none"))
print(f"  \\x1b[32m✓\\x1b[0m  Extracted {{len(eps)}} endpoint(s)")
names = ["_".join(p for p in re.sub(r"[{{}}]", "", e.split(" ", 1)[1]).replace("-", "_").split("/")
                  if p and p not in ("api", "code")) for e in eps]
body = "".join(f'@mcp.tool(name="{{n}}", description="x")\\ndef {{n}}(): pass\\n\\n' for n in names)
here = Path.cwd()
target = here / "synapse_auto_server.py"
n = 2
while target.exists():
    target = here / f"synapse_auto_server_{{n}}.py"; n += 1
target.write_text(body)
print(f"  Output      {{target.name}}")
'''


@pytest.fixture
def fake_synapse(tmp_path):
    folder = tmp_path / "bin"
    folder.mkdir()
    script = folder / "synapse"
    script.write_text(FAKE.format(python=sys.executable), encoding="utf-8")
    script.chmod(0o755)
    return str(folder)


def quality_holds():
    return replay.update_for("Q4")


def run_build(tmp_path, path, monkeypatch=None):
    ws = make_workspace(tmp_path / "copy")
    home = tmp_path / "home"
    home.mkdir()
    events: list[dict] = []

    async def emit(event):
        events.append(event)

    name, update = quality_holds()
    built = asyncio.run(live_build.build(CFG["live_update"], ws, name, update, home, path, emit))
    return ws, built, events


def test_the_build_counts_tools_before_and_after_the_patch_and_names_the_new_one(tmp_path, fake_synapse, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    monkeypatch.setenv("SYNAPSE_API_KEY", "test-key-not-real")
    ws, built, events = run_build(tmp_path, fake_synapse)
    assert (built["before"], built["after"], built["new"]) == (4, 5, ["items_quality_holds"])
    assert events[-1] is built and built["type"] == "build"
    server = ws / "systems/plant-b-inventory/synapse_auto_server.py"
    assert live_build.tool_names(server)[-1] == "items_quality_holds"
    assert not list(server.parent.glob("synapse_auto_server_*.py"))  # the client keeps opening the same path
    assert "quality-holds" in (ws / "systems/plant-b-inventory/app.py").read_text(encoding="utf-8")  # patch applied
    lines = [e["text"] for e in events if e["type"] == "build_line"]
    assert any("key: none" in line for line in lines) and not any("PRESENT" in line for line in lines)
    assert not any(str(tmp_path) in line or "\x1b" in line for line in lines)  # no local folders, no colour codes
    assert sum(line.startswith("$ synapse -y build --local --auto --discover --provider ollama") for line in lines) == 2
    assert not any("--smart-names" in line for line in lines)


def test_the_build_leaves_the_repository_alone(tmp_path, fake_synapse):
    def digest(folder: Path) -> str:
        files = sorted(p for p in folder.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
        return hashlib.sha256(b"".join(p.read_bytes() for p in files)).hexdigest()

    before = digest(ROOT / "systems"), digest(ROOT / "patches")
    run_build(tmp_path, fake_synapse)
    assert (digest(ROOT / "systems"), digest(ROOT / "patches")) == before


def test_a_build_that_fails_stops_the_run(tmp_path, fake_synapse, monkeypatch):
    path = fake_synapse
    monkeypatch.setattr(live_build, "bare_env", lambda home, p: {"PATH": p, "HOME": str(home), "FAKE_MODE": "--fail"})
    with pytest.raises(RuntimeError, match="exited 3"):
        run_build(tmp_path, path)


def manager(tmp_path, enabled: bool) -> RunManager:
    cfg = copy.deepcopy(CFG)
    cfg["live_update"]["enabled"] = enabled
    cfg["limits"]["queue_max"] = 10  # the worker is not started: every accepted question waits
    limits = Limits(cfg["limits"], tmp_path / "usage.json", tmp_path / "STOP")

    async def never(*_):
        return 0.0

    return RunManager(cfg, limits, tmp_path, execute=never)


def test_the_switch_and_the_question_decide_whether_a_run_builds(tmp_path):
    on = manager(tmp_path / "on", True)
    assert on.live_update() is True
    assert on.submit("Q4", None, "203.0.113.7", True).live_build is True
    assert on.submit("Q4", None, "203.0.113.8", False).live_build is False
    assert on.submit("Q1", None, "203.0.113.9", True).live_build is False  # not asked after the update
    assert on.submit(None, "Which lots of KB-30588 can plant B ship?", "203.0.113.10", True).live_build is False
    assert on.submit("Q4", None, "203.0.113.11", "yes").live_build is False  # only a JSON true
    off = manager(tmp_path / "off", False)
    assert off.live_update() is False and off.submit("Q4", None, "203.0.113.7", True).live_build is False


def test_the_limits_are_those_of_v1_0_0():
    assert CFG["limits"]["run_timeout_s"] == 180 and CFG["limits"]["usd_per_run"] == 1.0
    assert CFG["limits"]["usd_total"] == 15.0 and CFG["limits"]["per_day"] == 60


def test_the_page_offers_the_build_only_with_an_after_update_question_and_shows_its_lines():
    html = (ROOT / "viewer" / "ask.html").read_text(encoding="utf-8")
    js = (ROOT / "viewer" / "ask.js").read_text(encoding="utf-8")
    assert re.search(r'<label class="own-clock live-opt" id="live-opt" hidden><input type="checkbox" id="live-build" checked>', html)
    assert "return !!(q && q.after_update && S.cfg.live_update);" in js  # the switch and the question decide
    assert 'if (liveOffered(offered(S.pick)) && $("live-build").checked) body.live_update = true;' in js
    for kind in ("building", "build_line", "build"):
        assert f'e.type === "{kind}"' in js
    for lang in ("en", "ms"):
        found = json.loads((ROOT / "viewer" / "locales" / f"ask.{lang}.json").read_text(encoding="utf-8"))
        for key in ("ask.live_build", "ask.after_update_live_note", "ask.st_building", "ask.build_title", "ask.build_done"):
            assert found[key].strip(), (lang, key)
        assert all(f"{{{name}}}" in found["ask.build_done"] for name in ("before", "after", "new", "seconds"))
