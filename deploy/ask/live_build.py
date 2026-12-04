"""The live update built during a visitor's run (config/ask.toml [live_update], docs/02-DECISIONS.md D47).

Without this, a run asked after the live update (Q4) gets the patch and the server Synapse wrote for it when the update was
recorded (eval.replay.prepare_update). With it, Synapse writes that server again inside the run's temporary copy while the
visitor watches, with no key and without --smart-names, the same commands as the README's "The Synapse steps without a key":

    synapse -y build --local --auto --discover --provider ollama --endpoints "<the plant's exposed endpoints>"
    git apply <the update's patch>
    synapse -y build --local --auto --discover --provider ollama --endpoints "<the same, plus the update's endpoints>"

The first build gives the "before" tool list (Synapse's own names, as in the second), so the new tool is told apart by
name. `--provider ollama` only passes the CLI's provider check: auto mode writes passthrough tools and calls no model. The
process gets PATH, HOME and LANG only, so no key can reach it. Every line Synapse prints becomes an event, with the copy's
folder shortened to "."; systems/, patches/ and the committed servers are never touched.
"""
from __future__ import annotations

import asyncio
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Awaitable, Callable

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from build_servers import SERVER_FILE, endpoint_list, keep_server_path, systems as build_systems  # noqa: E402 (scripts/)
from live_updates import clean_git_env  # noqa: E402 (scripts/)

TOOL = re.compile(r'@mcp\.tool\(\s*name="([^"]+)"')
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
Emit = Callable[[dict], Awaitable[None]]


def command(cfg: dict, endpoints: list[str]) -> list[str]:
    return [cfg["command"], "-y", "build", "--local", "--auto", "--discover", "--provider", cfg["provider"],
            "--endpoints", ",".join(endpoints)]


def bare_env(home: Path, path: str) -> dict[str, str]:
    """All the environment Synapse gets: no key of any kind, telemetry off."""
    return {"PATH": path, "HOME": str(home), "LANG": "C.UTF-8", "SYNAPSE_TELEMETRY": "0", "NO_COLOR": "1"}


def tool_names(server: Path) -> list[str]:
    return TOOL.findall(server.read_text(encoding="utf-8")) if server.is_file() else []


def shown(line: str, hide: list[str]) -> str:
    text = ANSI.sub("", line).rstrip()
    for folder in hide:
        text = text.replace(folder, ".")
    return text


async def synapse(cfg: dict, endpoints: list[str], folder: Path, env: dict, hide: list[str], emit: Emit,
                  step: str) -> list[str]:
    """One build in `folder`; its output lines become events. Returns the tool names of the server it wrote."""
    before = {p.name for p in folder.glob("synapse_auto_server*.py")}
    cmd = command(cfg, endpoints)
    await emit({"type": "build_line", "step": step, "text": "$ " + " ".join(cmd[:-1]) + f' "{cmd[-1]}"'})
    proc = await asyncio.create_subprocess_exec(*cmd, cwd=folder, env=env, stdout=asyncio.subprocess.PIPE,
                                                stderr=asyncio.subprocess.STDOUT)
    sent, cap = 0, int(cfg["lines_max"])
    assert proc.stdout is not None
    async for raw in proc.stdout:
        text = shown(raw.decode("utf-8", "replace"), hide)
        if text.strip() and sent < cap:
            sent += 1
            await emit({"type": "build_line", "step": step, "text": text})
    if await proc.wait() != 0:
        raise RuntimeError(f"synapse build ({step}) exited {proc.returncode}")
    keep_server_path(folder, before)
    names = tool_names(folder / SERVER_FILE)
    if not names:
        raise RuntimeError(f"synapse build ({step}) wrote no tools")
    return names


async def build(cfg: dict, workspace: Path, name: str, update: dict, home: Path, path: str, emit: Emit) -> dict:
    """Before build, patch, after build in the run's copy. Returns (and emits) the "build" event: tools before and after."""
    started = time.monotonic()
    system = build_systems(workspace)[update["system"]]
    folder = Path(system["dir"])
    env, hide = bare_env(home, path), [str(workspace), str(home)]
    before = await synapse(cfg, endpoint_list(system, None), folder, env, hide, emit, "before")
    await emit({"type": "build_line", "step": "patch", "text": f"$ git apply {update['patch']}"})
    await asyncio.to_thread(subprocess.run, ["git", "apply", str(ROOT / update["patch"])], cwd=workspace,
                            check=True, env=clean_git_env(), capture_output=True)
    after = await synapse(cfg, endpoint_list(system, name), folder, env, hide, emit, "after")
    new = [t for t in after if t not in before]
    event = {"type": "build", "system": update["system"], "before": len(before), "after": len(after), "new": new,
             "before_tools": before, "seconds": round(time.monotonic() - started, 1)}
    await emit(event)
    return event
