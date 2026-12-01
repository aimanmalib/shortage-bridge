"""Live updates from config/endpoints.toml (J4): names, shell settings, which patch is applied, Synapse's cache folder check."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys

from plant_b_fixture import ROOT

sys.path.insert(0, str(ROOT / "scripts"))

import live_updates  # noqa: E402


def clean_env() -> dict[str, str]:
    """No GIT_* from a hook: they would point git at the real repository."""
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def test_names_are_unique_and_the_default_comes_first():
    updates = live_updates.load()
    assert live_updates.default() == next(iter(updates)) == "quality-holds"
    assert {"quality-holds", "inbound"} <= set(updates)
    for name, update in updates.items():
        assert (ROOT / update["patch"]).is_file(), name
        assert update["system"] == "plant_b_inventory"


def test_shell_settings_survive_bash_quoting():
    script = live_updates.shell("inbound") + '\nprintf "%s|%s|%s|%s\\n" "$NAME" "$RESEED" "$SCORED" "$ASK"'
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True).stdout
    name, reseed, scored, ask = out.rstrip("\n").split("|", 3)
    assert (name, reseed, scored) == ("inbound", "1", "0")
    assert ask == live_updates.load()["inbound"]["ask"]
    default = subprocess.run(["bash", "-c", live_updates.shell("quality-holds") + '\necho "$ASK $SCORED $DEFAULT"'],
                             capture_output=True, text=True, check=True).stdout.split()
    assert default == ["Q4", "1", "1"]


def test_unknown_name_is_refused(capsys):
    assert live_updates.main(["shell", "nope"]) == 2
    assert "known: quality-holds" in capsys.readouterr().err


def test_cache_counts_only_in_the_folder_that_wrote_it(tmp_path):
    folder = tmp_path / "plant"
    (folder / ".synapse").mkdir(parents=True)
    assert not live_updates.cache_here(folder)
    cache = folder / ".synapse" / "surface_cache.json"
    cache.write_text(json.dumps({"repo_hash": hashlib.sha256(str(folder.resolve()).encode()).hexdigest()}))
    assert live_updates.cache_here(folder)
    moved = tmp_path / "elsewhere"
    shutil.copytree(folder, moved)
    assert not live_updates.cache_here(moved)
    cache.write_text("not json")
    assert not live_updates.cache_here(folder)


def test_applied_names_the_patch_that_is_in_the_working_tree(tmp_path):
    work = tmp_path / "repo"
    for part in ("config", "patches", "eval"):
        shutil.copytree(ROOT / part, work / part, ignore=shutil.ignore_patterns("__pycache__", "*.py"))
    shutil.copytree(ROOT / "systems" / "plant-b-inventory", work / "systems" / "plant-b-inventory",
                    ignore=shutil.ignore_patterns("__pycache__", ".synapse"))
    env = clean_env()
    subprocess.run(["git", "init", "-q"], cwd=work, env=env, check=True)
    assert live_updates.applied(work) == []
    subprocess.run(["git", "apply", "patches/plant-b-inbound.patch"], cwd=work, env=env, check=True)
    assert live_updates.applied(work) == ["inbound"]
    subprocess.run(["git", "apply", "patches/plant-b-quality-holds.patch"], cwd=work, env=env, check=True)
    assert live_updates.applied(work) == ["quality-holds", "inbound"]
