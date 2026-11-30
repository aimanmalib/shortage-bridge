"""Shared loader for the plant B app: fresh seeded database per test, app imported from a given file."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_DIR = ROOT / "systems" / "plant-b-inventory"
PATCH = ROOT / "patches" / "plant-b-quality-holds.patch"
sys.path.insert(0, str(ROOT / "scripts"))

import seed  # noqa: E402


def build_db(tmp_path: Path) -> Path:
    return seed.build(APP_DIR / "seed.sql", tmp_path / "plant-b.sqlite")


def load_app(app_file: Path = APP_DIR / "app.py", name: str = "plant_b_app"):
    """Import a plant B app.py under a unique module name (its folder name is not a valid package name)."""
    spec = importlib.util.spec_from_file_location(name, app_file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.app
