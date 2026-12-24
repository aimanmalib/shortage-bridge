"""The containers' health checks follow the house policy (every 120 s, at most 3 retries, a 30 s start period probed
every 2 s) and the Ask it live probe stays cheap: standard library only, no app import, port from config/ask.toml."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from deploy.ask import health

ROOT = Path(__file__).resolve().parents[1]
DEPLOY = ROOT / "deploy"


def healthcheck(dockerfile: Path) -> tuple[dict, str]:
    text = re.sub(r"\\\n", " ", dockerfile.read_text(encoding="utf-8"))
    lines = [line for line in text.splitlines() if line.lstrip().startswith("HEALTHCHECK")]
    assert len(lines) == 1, lines
    options, _, cmd = lines[0].partition(" CMD ")
    return dict(re.findall(r"--([a-z-]+)=(\d+)s?\b", options)), cmd.strip()


@pytest.mark.parametrize("dockerfile", [DEPLOY / "Dockerfile", DEPLOY / "ask" / "Dockerfile"], ids=["web", "ask"])
def test_health_check_follows_the_house_policy(dockerfile):
    opts, _ = healthcheck(dockerfile)
    assert int(opts["interval"]) == 120
    assert 1 <= int(opts["retries"]) <= 3
    assert int(opts["start-period"]) >= 30
    assert 0 < int(opts["start-interval"]) <= 3
    assert int(opts["timeout"]) <= 10


def test_ask_image_runs_the_cheap_probe():
    _, cmd = healthcheck(DEPLOY / "ask" / "Dockerfile")
    assert json.loads(cmd) == ["python", "-m", "deploy.ask.health"]


def test_the_probe_does_not_import_the_app():
    code = ("import sys, deploy.ask.health; "
            "print(sorted(m for m in ('fastapi', 'uvicorn', 'anthropic', 'agent', 'deploy.ask.app') if m in sys.modules))")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    assert out.strip() == "[]"


def test_the_probe_reads_the_port_from_config():
    import tomllib

    cfg = tomllib.loads((ROOT / "config" / "ask.toml").read_text(encoding="utf-8"))
    assert health.port() == int(cfg["service"]["port"])


def serve(status: int, body: bytes):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(status if self.path == "/api/ask/health" else 404)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.mark.parametrize("status, body, want", [
    (200, b'{"ok":true,"open":false}', 0),
    (200, b'{"ok":false,"open":true}', 1),
    (500, b'{"ok":true}', 1),
    (200, b"not json", 1),
    (200, b"[]", 1),
])
def test_the_probe_answers_from_the_health_route(tmp_path, status, body, want):
    server = serve(status, body)
    try:
        config = tmp_path / "ask.toml"
        config.write_text(f"[service]\nport = {server.server_address[1]}\n", encoding="utf-8")
        assert health.check(config, timeout=2) == want
    finally:
        server.shutdown()


def test_the_probe_fails_when_nothing_listens(tmp_path):
    server = HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    port = server.server_address[1]
    server.server_close()
    config = tmp_path / "ask.toml"
    config.write_text(f"[service]\nport = {port}\n", encoding="utf-8")
    assert health.check(config, timeout=2) == 1
