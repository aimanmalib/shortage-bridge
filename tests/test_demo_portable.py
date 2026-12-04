"""The demo scripts run on Linux, macOS and WSL: no platform hash tool, and a clear refusal of a Python older than 3.12.

Runs demo/common.sh from a temporary copy of the repo layout, so the real .venv and the plant sources are never touched.
"""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "tests" / "baseline_sha256.txt"
BASH = shutil.which("bash") or "/bin/bash"


def _layout(tmp: Path, with_python: bool) -> Path:
    """A temporary repo root holding demo/common.sh, the baseline list and the files it names."""
    (tmp / "demo").mkdir()
    shutil.copy(ROOT / "demo" / "common.sh", tmp / "demo" / "common.sh")
    (tmp / "tests").mkdir()
    shutil.copy(BASELINE, tmp / "tests" / "baseline_sha256.txt")
    for line in BASELINE.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rel = line.split(None, 1)[1].lstrip("*")
            (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / rel, tmp / rel)
    if with_python:
        (tmp / ".venv" / "bin").mkdir(parents=True)
        (tmp / ".venv" / "bin" / "python").symlink_to(sys.executable)
    return tmp


def _run(root: Path, call: str, env: dict | None = None) -> subprocess.CompletedProcess:
    script = f'source "{root}/demo/common.sh"; {call}'
    return subprocess.run([BASH, "-c", script], capture_output=True, text=True, env=env, timeout=60)


def test_demo_scripts_use_no_platform_hash_tool():
    word = re.compile(r"(^|[^A-Za-z0-9_])(sha256sum|shasum)([^A-Za-z0-9_]|$)")
    found = [f"{p.name}:{n}" for p in sorted((ROOT / "demo").glob("*.sh"))
             for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if word.search(line)]
    assert found == []
    assert "check_sha256 tests/baseline_sha256.txt" in (ROOT / "demo" / "reset.sh").read_text(encoding="utf-8")


def test_check_sha256_passes_on_the_baseline_and_names_a_changed_file(tmp_path):
    root = _layout(tmp_path, with_python=True)
    ok = _run(root, "check_sha256 tests/baseline_sha256.txt")
    assert ok.returncode == 0, ok.stderr

    first = BASELINE.read_text(encoding="utf-8").splitlines()[0].split(None, 1)[1]
    data = bytearray((root / first).read_bytes())
    data[0] ^= 1
    (root / first).write_bytes(bytes(data))
    bad = _run(root, "check_sha256 tests/baseline_sha256.txt")
    assert bad.returncode != 0
    assert first in bad.stderr

    (root / first).unlink()
    gone = _run(root, "check_sha256 tests/baseline_sha256.txt")
    assert gone.returncode != 0 and f"{first}: missing" in gone.stderr


def _refusal(tmp_path: Path, fake_python: str | None) -> tuple[Path, subprocess.CompletedProcess]:
    """Run ensure_venv with a PATH holding only the tools common.sh needs and, when given, a fake python3 script."""
    (tmp_path / "repo").mkdir()
    root = _layout(tmp_path / "repo", with_python=False)
    fakebin = tmp_path / "bin"
    fakebin.mkdir()
    if fake_python is not None:
        fake = fakebin / "python3"
        fake.write_text(fake_python, encoding="utf-8")
        fake.chmod(0o755)
    for tool in ("dirname", "date"):  # common.sh needs these; nothing else from the host PATH (no python3.12)
        (fakebin / tool).symlink_to(shutil.which(tool))
    env = {"PATH": str(fakebin), "HOME": str(tmp_path)}
    return root, _run(root, "ensure_venv; echo reached", env=env)


def _refusal_sentence(found: str) -> str:
    return (f"This demo needs Python 3.12 or newer and found {found}; install Python 3.12 or newer "
            "(for example: brew install python@3.12) and run it again.")


def test_ensure_venv_refuses_an_old_python_without_creating_a_venv(tmp_path):
    root, res = _refusal(tmp_path, '#!/bin/sh\necho "3.9.6"\n')
    assert res.returncode == 2, (res.stdout, res.stderr)
    assert "reached" not in res.stdout
    assert res.stderr.strip() == _refusal_sentence("Python 3.9.6")  # the version is named once
    assert not (root / ".venv").exists()


def test_ensure_venv_without_any_python_names_that_in_one_sentence(tmp_path):
    root, res = _refusal(tmp_path, None)
    assert res.returncode == 2, (res.stdout, res.stderr)
    assert "reached" not in res.stdout
    assert res.stderr.strip() == _refusal_sentence("no working python3")
    assert not (root / ".venv").exists()
