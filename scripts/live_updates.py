"""Live updates from config/endpoints.toml (`[<system>.live_update.<name>]`): one patch that adds endpoints to one system.

Usage: live_updates.py names                 every update name, the default first
       live_updates.py shell [NAME]          shell assignments for demo/live_update.sh (NAME, SYSTEM, PATCH, RESEED, ASK, SCORED, DEFAULT)
       live_updates.py applied               names whose patch is applied to the working tree right now
       live_updates.py cache-here SYSTEM     exit 0 when Synapse's scan cache for SYSTEM was written in this very folder
       live_updates.py dirs                  one line per system: key, tab, folder (from config/ports.toml)

Synapse CLI 0.1.9 keys its scan cache (`.synapse/surface_cache.json`, field `repo_hash`) by the SHA-256 of the system
folder's absolute path. A build without --discover reuses that scan only in the folder that wrote it; anywhere else it
rescans (docs/SYNAPSE-FIELD-NOTES.md, note 8).
"""
from __future__ import annotations

import hashlib
import json
import os
import shlex
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = Path(".synapse") / "surface_cache.json"


def load(root: Path = ROOT) -> dict[str, dict]:
    """name -> {system, patch, endpoints, reseed, ask, recorded_server}, in file order. Names are unique across systems.
    `recorded_server` is the Synapse-generated server kept for the no-key replay, or None."""
    endpoints = tomllib.loads((root / "config" / "endpoints.toml").read_text(encoding="utf-8"))
    out: dict[str, dict] = {}
    for system, entry in endpoints.items():
        for name, update in entry.get("live_update", {}).items():
            if name in out:
                raise ValueError(f"live update {name!r} is defined twice")
            out[name] = {"system": system, "patch": update["patch"], "endpoints": list(update["endpoints"]),
                         "reseed": bool(update.get("reseed", False)), "ask": update["ask"],
                         "recorded_server": update.get("recorded_server")}
    return out


def default(root: Path = ROOT) -> str:
    return next(iter(load(root)))


def question_ids(root: Path = ROOT) -> set[str]:
    questions = tomllib.loads((root / "eval" / "questions.toml").read_text(encoding="utf-8"))
    return {k for k, v in questions.items() if isinstance(v, dict) and "text" in v}


def clean_git_env() -> dict[str, str]:
    """Git hooks export GIT_DIR and friends; they must not point `git apply` at another repository."""
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def applied(root: Path = ROOT) -> list[str]:
    """Updates whose patch reverses cleanly, i.e. is applied to the working tree."""
    return [name for name, u in load(root).items()
            if subprocess.run(["git", "apply", "-R", "--check", u["patch"]], cwd=root, env=clean_git_env(),
                              capture_output=True).returncode == 0]


def system_dirs(root: Path = ROOT) -> dict[str, str]:
    ports = tomllib.loads((root / "config" / "ports.toml").read_text(encoding="utf-8"))
    return {key: value["dir"] for key, value in ports.items() if isinstance(value, dict) and "dir" in value}


def cache_here(system_dir: Path) -> bool:
    cache = system_dir / CACHE
    if not cache.is_file():
        return False
    try:
        recorded = json.loads(cache.read_text(encoding="utf-8")).get("repo_hash")
    except (ValueError, AttributeError):
        return False
    return recorded == hashlib.sha256(str(system_dir.resolve()).encode()).hexdigest()


def shell(name: str, root: Path = ROOT) -> str:
    update = load(root)[name]
    values = {"NAME": name, "SYSTEM": update["system"], "PATCH": update["patch"], "RESEED": int(update["reseed"]),
              "ASK": update["ask"], "SCORED": int(update["ask"] in question_ids(root)), "DEFAULT": int(name == default(root))}
    return "\n".join(f"{k}={shlex.quote(str(v))}" for k, v in values.items())


def main(argv: list[str]) -> int:
    known = load()
    if argv[:1] == ["names"]:
        print("\n".join(known))
        return 0
    if argv[:1] == ["shell"] and len(argv) <= 2:
        name = argv[1] if len(argv) == 2 else default()
        if name not in known:
            print(f"unknown live update {name!r}; known: {', '.join(known)}", file=sys.stderr)
            return 2
        print(shell(name))
        return 0
    if argv[:1] == ["applied"]:
        print("\n".join(applied()))
        return 0
    if argv[:1] == ["dirs"]:
        print("\n".join(f"{key}\t{folder}" for key, folder in system_dirs().items()))
        return 0
    if argv[:1] == ["cache-here"] and len(argv) == 2:
        dirs = system_dirs()
        if argv[1] not in dirs:
            print(f"unknown system {argv[1]!r}", file=sys.stderr)
            return 2
        return 0 if cache_here(ROOT / dirs[argv[1]]) else 1
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
