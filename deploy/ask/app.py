"""HTTP API of "Ask it live" (config/ask.toml). The page is static (viewer/ask.html); this service only answers /api/ask/*.

    GET  /api/ask/health               is the service up, is asking open
    GET  /api/ask/config               the offered questions, the limits, what this visitor has left
    POST /api/ask/runs                 {"question_id": "Q1"} or {"text": "..."} -> 201 {"run_id", "ahead"} | 400 | 429
    GET  /api/ask/runs/<id>/events     ?after=<n>: events numbered n and up; waits a while when there are none yet
    GET  /api/ask/runs/<id>/trace      the agent's own trace of that run, as JSON lines

Run: uvicorn deploy.ask.app:create_app --factory (the container's command). The key comes from the environment or
.env and is never returned. For a local look at the page and the API on one port:
ASK_STATIC=viewer .venv/bin/python -m uvicorn deploy.ask.app:create_app --factory --port 8790
"""
from __future__ import annotations

import json
import os
import sys
import tomllib
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.config import agent_settings, load_api_key  # noqa: E402
from agent.schema import FIELDS as ANSWER_FIELDS  # noqa: E402
from deploy.ask.limits import Limits, Refusal, client_ip  # noqa: E402
from deploy.ask.runs import Run, RunManager, public_trace  # noqa: E402

BODY_MAX = 4096
HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}


def load_config() -> dict:
    return tomllib.loads((ROOT / "config" / "ask.toml").read_text(encoding="utf-8"))


def build_manager(cfg: dict) -> RunManager:
    state = ROOT / cfg["service"]["state_dir"]
    enabled = bool(cfg["service"]["enabled"]) and bool(load_api_key())
    limits = Limits(cfg["limits"], state / "usage.json", state / cfg["service"]["stop_file"], enabled=enabled)
    return RunManager(cfg, limits, state)


def reply(body: dict, status: int = 200, extra: dict | None = None) -> JSONResponse:
    return JSONResponse(body, status_code=status, headers={**HEADERS, **(extra or {})})


def create_app(cfg: dict | None = None, manager: RunManager | None = None) -> FastAPI:
    cfg = cfg or load_config()
    manager = manager or build_manager(cfg)
    limits = manager.limits

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await manager.start()
        yield
        await manager.stop()

    app = FastAPI(title="Shortage Bridge: ask it live", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    def visitor(request: Request) -> str:
        peer = request.client.host if request.client else ""
        return client_ip(request.headers, peer, cfg["client_ip"])

    def find(run_id: str) -> Run | None:
        return manager.get(run_id)

    async def small_json(request: Request) -> dict | None:
        """The request body as a JSON object, or None. The size is refused from the header before anything is read, and
        reading stops at the limit. Only application/json from this site's own pages: a form or a cross-site script
        cannot make a visitor's browser ask a question."""
        declared = request.headers.get("content-length", "")
        kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
        origin = request.headers.get("origin")
        if not declared.isdigit() or int(declared) > BODY_MAX or kind != "application/json":
            return None
        if origin and urlsplit(origin).netloc != request.headers.get("host", ""):
            return None
        raw = b""
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > BODY_MAX:
                return None
        try:
            body = json.loads(raw)
        except ValueError:
            return None
        return body if isinstance(body, dict) else None

    @app.get("/api/ask/health")
    async def health():
        """For the container's health check and the scheduled check: is the worker alive, may a visitor ask, how much
        of the budget is gone, and did the last runs end on an error. No visitor data."""
        return reply({"ok": manager.alive(), "open": limits.open(), "budget": limits.budget_for(manager.busy()),
                      "day": limits.day_left(), "spent_share": limits.spent_share(), "failing": manager.broken_streak >= 2})

    @app.get("/api/ask/config")
    async def config(request: Request):
        lim = cfg["limits"]
        return reply({
            "questions": manager.offered(), "scenario_prefix": cfg["questions"]["scenario_prefix"],
            "model": agent_settings()["model"]["name"], "recorded_runs_url": cfg["service"]["recorded_runs_url"],
            "fields": [name for name in ANSWER_FIELDS if name not in ("evidence", "narrative")],
            "limits": {k: lim[k] for k in ("per_ip_per_hour", "per_day", "question_min_chars", "question_max_chars",
                                            "run_timeout_s", "keep_runs_hours")},
            "remaining": limits.remaining(visitor(request), manager.busy()), "busy": manager.busy(),
            "live_update": manager.live_update()})

    @app.post("/api/ask/runs")
    async def ask(request: Request):
        body = await small_json(request)
        if body is None:
            return reply({"reason": "question"}, 400)
        ip = visitor(request)
        outcome = manager.submit(body.get("question_id"), body.get("text"), ip, body.get("live_update", False))
        if isinstance(outcome, Refusal):
            status = 400 if outcome.reason == "question" else 429
            extra = {"Retry-After": str(outcome.retry_after_s)} if outcome.retry_after_s else None
            return reply({"reason": outcome.reason, "retry_after_s": outcome.retry_after_s,
                          "remaining": limits.remaining(ip, manager.busy())}, status, extra)
        return reply({"run_id": outcome.id, "ahead": outcome.events[0]["ahead"], "question_id": outcome.question_id,
                      "question": outcome.text, "live_build": outcome.live_build, "remaining": limits.remaining(ip, manager.busy())}, 201)

    @app.get("/api/ask/runs/{run_id}/events")
    async def events(run_id: str, after: int = 0):
        run = find(run_id)
        if run is None:
            return reply({"reason": "unknown_run"}, 404)
        found, done = await manager.wait_events(run, max(0, after), float(cfg["limits"]["long_poll_s"]))
        return reply({"events": found, "next": max(0, after) + len(found), "done": done and max(0, after) + len(found) >= len(run.events)})

    @app.get("/api/ask/runs/{run_id}/trace")
    async def trace(run_id: str):
        run = find(run_id)
        path = manager.trace_file(run) if run else None
        if path is None:
            return reply({"reason": "unknown_run"}, 404)
        return Response(public_trace(path), media_type="application/x-ndjson",
                        headers={**HEADERS, "Content-Disposition": f'attachment; filename="{path.name}"'})

    static = os.environ.get("ASK_STATIC")
    if static:  # local look only: in production nginx serves the page (deploy/nginx.conf)
        from fastapi.staticfiles import StaticFiles

        folder = (ROOT / static).resolve()

        @app.get("/ask")
        async def page():
            return FileResponse(folder / "ask.html", headers={"Cache-Control": "no-cache"})

        app.mount("/", StaticFiles(directory=folder, html=True), name="static")
    return app
