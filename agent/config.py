"""Settings the agent reads: config/*.toml and the API key from the environment or .env. No values live in code."""
from __future__ import annotations

import hashlib
import os
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config"


def load_toml(name: str) -> dict:
    return tomllib.loads((CONFIG / name).read_text(encoding="utf-8"))


def systems() -> dict[str, dict]:
    """Plant systems from config/ports.toml, keyed by system key (plant_a_erp, plant_b_inventory)."""
    cfg = load_toml("ports.toml")
    return {k: v for k, v in cfg.items() if isinstance(v, dict) and "dir" in v and "label" in v}


def agent_settings() -> dict:
    return load_toml("agent.toml")


def client_config_sha256() -> str:
    """Hash of every file that decides how the agent reaches the servers (K8: unchanged across the live update)."""
    digest = hashlib.sha256()
    for name in ("ports.toml", "agent.toml"):
        digest.update(name.encode() + b"\0" + (CONFIG / name).read_bytes())
    digest.update(Path(__file__).read_bytes())
    digest.update((Path(__file__).parent / "mcp_client.py").read_bytes())
    return digest.hexdigest()


def load_api_key(env_file: Path | None = None) -> str | None:
    """ANTHROPIC_API_KEY from the environment, else from .env (KEY=value lines). The key is never printed or logged."""
    if os.environ.get("ANTHROPIC_API_KEY"):
        return os.environ["ANTHROPIC_API_KEY"]
    path = env_file or ROOT / ".env"
    if not path.is_file():
        return None
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip() == "ANTHROPIC_API_KEY" and value.strip():
            return value.strip().strip('"').strip("'")
    return None
