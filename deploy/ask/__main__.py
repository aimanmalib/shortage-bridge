"""Run or check the "Ask it live" service with the host and port from config/ask.toml.

    python -m deploy.ask              serve (the container's command)
    python -m deploy.ask --health     exit 0 when the local service answers /api/ask/health (the container's health check)
    python -m deploy.ask --selftest   no model, no network: build a run's copy with the live update (Synapse builds it
                                      when config/ask.toml [live_update] is on), start both plant apps, open both MCP
                                      servers, call one argument-free tool on each, stop everything
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import urllib.request
from contextlib import AsyncExitStack
from pathlib import Path

from deploy.ask.app import create_app, load_config
from deploy.ask.runs import ROOT


def health(port: int) -> int:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ask/health", timeout=4) as response:
            return 0 if response.status == 200 and json.load(response).get("ok") else 1
    except OSError:
        return 1


async def _tools(known: dict) -> list[str]:
    from agent.mcp_client import SEP, open_toolbox

    lines = []
    async with AsyncExitStack() as stack:
        box = await open_toolbox(stack, known=known)
        for server in box.listing:
            free = next(t["name"] for t in box.tools if t["name"].startswith(server["label"] + SEP)
                        and not t["input_schema"].get("properties"))
            done = await box.call("selftest", free, {})
            if done.is_error:
                raise RuntimeError(f"{free} failed: {done.output[:200]}")
            lines.append(f"plant {server['label']}: {len(server['tools'])} tools, {free.partition(SEP)[2]} answered")
    return lines


def selftest() -> int:
    sys.path.insert(0, str(ROOT / "scripts"))
    import apps  # scripts/apps.py
    import seed  # scripts/seed.py
    from agent.config import systems
    from eval import replay
    from eval.run_eval import app_env, make_workspace, workspace_systems

    name, update = next((n, u) for n, u in replay.live_updates.load().items() if u.get("recorded_server"))
    with tempfile.TemporaryDirectory(prefix="shortage-ask-selftest-") as tmp:
        ws = make_workspace(Path(tmp))
        built = ""
        live = load_config().get("live_update", {})
        if live.get("enabled"):  # the image must carry a working Synapse: build the update the way a visitor's run does
            from deploy.ask import live_build

            async def quiet(_event: dict) -> None:
                return None

            home = Path(tmp) / "synapse-home"
            home.mkdir()
            event = asyncio.run(live_build.build(live, ws, name, update, home, os.environ.get("PATH", ""), quiet))
            built = f", Synapse built it here: {event['before']} -> {event['after']} tools (new: {', '.join(event['new'])})"
        else:
            replay.prepare_update(ws, update)
        known = workspace_systems(ws)
        dbs = {k: ws / "db" / Path(v["db"]).name for k, v in systems().items()}
        for key, path in dbs.items():
            seed.build(Path(known[key]["dir"]) / "seed.sql", path)
        apps.start(None, ws, app_env(dbs))
        try:
            lines = asyncio.run(_tools(known))
        finally:
            apps.stop()
    still = [k for k, v in systems().items() if apps.listening(v["host"], v["port"])]
    if still:
        print(f"selftest FAILED: still listening after stop: {', '.join(still)}", file=sys.stderr)
        return 1
    print(f"selftest ok (live update '{name}' applied{built}): " + "; ".join(lines) + "; both apps stopped")
    return 0


def main(argv: list[str]) -> int:
    service = load_config()["service"]
    if argv == ["--health"]:
        return health(int(service["port"]))
    if argv == ["--selftest"]:
        return selftest()
    if argv:
        print(__doc__, file=sys.stderr)
        return 2
    import uvicorn

    uvicorn.run(create_app(), host=service["host"], port=int(service["port"]), log_level="info")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
