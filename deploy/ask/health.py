"""Container health check for "Ask it live": exit 0 when the local service answers /api/ask/health with "ok": true.

Docker runs this on every interval, so it stays cheap: standard library only, and it does not import the app (FastAPI,
the agent and the run manager cost about 1.6 s of CPU per check; this costs about 0.1 s). The port is read from
config/ask.toml [service], the same file the service starts from.

    python -m deploy.ask.health
"""
from __future__ import annotations

import http.client
import json
import sys
import tomllib
from pathlib import Path

CONFIG = Path(__file__).resolve().parents[2] / "config" / "ask.toml"


def port(config: Path = CONFIG) -> int:
    with config.open("rb") as f:
        return int(tomllib.load(f)["service"]["port"])


def check(config: Path = CONFIG, timeout: float = 4.0) -> int:
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port(config), timeout=timeout)
        try:
            conn.request("GET", "/api/ask/health")
            response = conn.getresponse()
            return 0 if response.status == 200 and json.loads(response.read()).get("ok") is True else 1
        finally:
            conn.close()
    except (OSError, ValueError, KeyError, AttributeError, http.client.HTTPException):
        return 1


if __name__ == "__main__":
    sys.exit(check())
