"""demo/judge_day.sh (J8): the checks before the demo and the plan, run with --dry-run in a copy of the repository.
No network, no model, no app is started: the copy has no .env, Synapse is a stub script and HOME is a temporary folder
(so the nvm lookup in demo/common.sh finds nothing)."""
from __future__ import annotations

import logging
import os
import shutil
import socket
import subprocess
import sys
import tomllib

import pytest

from plant_b_fixture import ROOT

sys.path.insert(0, str(ROOT / "scripts"))
import list_tools  # noqa: E402


def clean_env(**extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k != "ANTHROPIC_API_KEY"}
    env.update(extra)
    return env


@pytest.fixture
def copy(tmp_path):
    """demo/, scripts/, agent/, config/, patches/ and systems/ in a temporary folder (a git repository, as live_updates.py
    needs one), a .venv whose python is this interpreter, a stub synapse and an empty HOME."""
    root = tmp_path / "repo"
    root.mkdir()
    env = clean_env()
    # Copied folder by folder, not from `git ls-files`: the gate runs this suite in a `git archive` export with no .git.
    skip = shutil.ignore_patterns("__pycache__", "*.sqlite", "discover")
    for folder in ("demo", "scripts", "agent", "config", "patches", "systems"):
        shutil.copytree(ROOT / folder, root / folder, ignore=skip)
    subprocess.run(["git", "init", "-q"], cwd=root, env=env, check=True)
    venv = root / ".venv" / "bin"
    venv.mkdir(parents=True)
    (venv / "python").write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    (venv / "python").chmod(0o755)
    stub = tmp_path / "bin"
    stub.mkdir()
    (stub / "synapse").write_text("#!/bin/sh\necho 0.0.0-stub\n")
    (stub / "synapse").chmod(0o755)
    (tmp_path / "home").mkdir()
    return root, stub, tmp_path / "home"


def run(root, args, path, home, **extra):
    env = clean_env(PATH=path, HOME=str(home), **extra)
    return subprocess.run(["bash", "demo/judge_day.sh", *args], cwd=root, env=env, capture_output=True, text=True,
                          timeout=60)


def base_path() -> str:
    return "/usr/bin:/bin"


def test_dry_run_with_a_key_plans_four_acts(copy):
    root, stub, home = copy
    out = run(root, ["--dry-run"], f"{stub}:{base_path()}", home, ANTHROPIC_API_KEY="test-key-not-real")
    assert out.returncode == 0, out.stdout + out.stderr
    assert "Plan (live)" in out.stdout
    for act in ("Act 1", "Act 2", "Act 3", "Act 4"):
        assert act in out.stdout
    assert "Dry run: checks passed" in out.stdout
    assert "test-key-not-real" not in out.stdout + out.stderr
    assert not (root / "runs").exists()


def test_dry_run_without_a_key_falls_back_to_the_replay(copy):
    root, stub, home = copy
    out = run(root, ["--dry-run"], f"{stub}:{base_path()}", home)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "API key: not found" in out.stdout
    assert "Plan (replay)" in out.stdout and "demo/run.sh --replay" in out.stdout
    assert "demo/live_update.sh --replay" in out.stdout  # no key: Q1, the recorded update, Q4
    viewer = tomllib.loads((ROOT / "config" / "judge_day.toml").read_text(encoding="utf-8"))["viewer_url"]
    assert f"{viewer}#update" in out.stdout
    assert "Act 1" not in out.stdout


def test_missing_synapse_is_a_sentence_and_exit_2(copy):
    root, _, home = copy
    out = run(root, [], base_path(), home, ANTHROPIC_API_KEY="test-key-not-real")
    assert out.returncode == 2
    assert "Synapse CLI is not installed" in out.stdout and "npm install -g" in out.stdout
    assert "Traceback" not in out.stdout + out.stderr
    assert not (root / "runs").exists()


def test_taken_port_is_a_sentence_and_exit_3(copy):
    root, stub, home = copy
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(1)
    port = sock.getsockname()[1]
    ports = root / "config" / "ports.toml"
    cfg = tomllib.loads(ports.read_text(encoding="utf-8"))
    old = cfg["plant_a_erp"]["port"]
    ports.write_text(ports.read_text(encoding="utf-8").replace(f"port = {old}", f"port = {port}", 1), encoding="utf-8")
    try:
        out = run(root, [], f"{stub}:{base_path()}", home, ANTHROPIC_API_KEY="test-key-not-real")
        dry = run(root, ["--dry-run"], f"{stub}:{base_path()}", home, ANTHROPIC_API_KEY="test-key-not-real")
    finally:
        sock.close()
    assert out.returncode == 3, out.stdout + out.stderr
    assert f"port {port} (plant_a_erp) is already in use" in out.stdout
    assert "Fix the 1 problem(s) above" in out.stdout
    assert not (root / "runs").exists()
    assert dry.returncode == 0 and "already in use" in dry.stdout


def test_unknown_option_is_refused(copy):
    root, stub, home = copy
    out = run(root, ["--now"], f"{stub}:{base_path()}", home)
    assert out.returncode == 2 and "unknown option --now" in out.stderr


def test_mcp_shutdown_noise_goes_to_the_log_not_the_terminal(tmp_path, monkeypatch, capsys):
    """Regression (J8 rehearsal, 2 Dec 2026): a server that had already exited made the MCP client print a chain of
    tracebacks in the middle of the live update."""
    monkeypatch.setattr(list_tools, "LOG_DIR", tmp_path)
    logger = logging.getLogger("mcp")
    handlers, propagate = list(logger.handlers), logger.propagate
    try:
        path = list_tools.log_to_file()
        try:
            raise ProcessLookupError(3, "No such process")
        except ProcessLookupError:
            logging.getLogger("mcp.os.posix.utilities").warning("Failed to kill process", exc_info=True)
        for h in logger.handlers:
            h.flush()
        assert capsys.readouterr().err == ""
        assert "Failed to kill process" in path.read_text(encoding="utf-8")
    finally:
        for h in logger.handlers:
            if h not in handlers:
                h.close()
        logger.handlers[:] = handlers
        logger.propagate = propagate
