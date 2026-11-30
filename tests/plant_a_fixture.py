"""Shared loader for the plant A app: fresh seeded database per test, app imported from its own folder."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_DIR = ROOT / "systems" / "plant-a-erp"
sys.path.insert(0, str(ROOT / "scripts"))

import seed  # noqa: E402


def build_db(tmp_path: Path) -> Path:
    return seed.build(APP_DIR / "seed.sql", tmp_path / "plant-a.sqlite")


def load_app():
    """Import systems/plant-a-erp/app.py under a unique name (its folder name is not a valid package name)."""
    if str(APP_DIR) not in sys.path:
        sys.path.insert(0, str(APP_DIR))
    spec = importlib.util.spec_from_file_location("plant_a_app", APP_DIR / "app.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.app
