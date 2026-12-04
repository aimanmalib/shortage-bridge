"""Live runs for "Ask it live" (config/ask.toml): one question at a time, each on fresh databases, every step an event.

One run: a temporary copy of config/ and systems/ (eval.run_eval.make_workspace), fresh databases from the seeds, both
plant apps, both Synapse-generated MCP servers, then the same agent loop the CLI and the evaluation use
(agent.loop.run_question) and the same oracle. A question asked after a live update (Q4) gets the update first
(eval.replay.prepare_update). The copy is deleted when the run ends, so a draft transfer request never outlives it.

The page follows a run by asking for the events after the last one it has (RunManager.wait_events). Events are built
from the agent's own trace file as it grows; the model's reasoning blocks and local folder names are left out.
"""
from __future__ import annotations

import asyncio
import json
import secrets
import shutil
import sys
import tempfile
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Awaitable, Callable

ROOT = Path(__file__).resolve().parents[2]
for _extra in (ROOT, ROOT / "scripts"):
    if str(_extra) not in sys.path:
        sys.path.insert(0, str(_extra))

from agent.mcp_client import SEP  # noqa: E402
from deploy.ask.limits import Limits, Refusal  # noqa: E402
from eval import replay  # noqa: E402
from eval.oracle import load_questions  # noqa: E402
from eval.score import load_trace, provenance, score  # noqa: E402

ADHOC = "adhoc"
FOLLOW_S = 0.15


@dataclass
class Run:
    id: str
    question_id: str
    text: str
    folder: Path
    created: float
    events: list[dict] = field(default_factory=list)
    done: bool = False
    changed: asyncio.Condition = field(default_factory=asyncio.Condition)
    spent: float = 0.0                 # model cost of this run so far, from its responses
    task: asyncio.Task | None = None   # the agent loop, so a run that passes the per-run cap can be stopped
    stopped: str | None = None         # why the service stopped it, when it did

    @property
    def scored(self) -> bool:
        return self.question_id != ADHOC


Executor = Callable[["RunManager", Run], Awaitable[float | None]]


def catalog(ids: list[str]) -> dict[str, dict]:
    """The offered questions, in the configured order: text, which file they come from, and whether they follow an update."""
    found: dict[str, dict] = {}
    for path in replay.question_files():
        group = "heldout" if "heldout" in path.name else "frozen"
        for qid, question in load_questions(path).items():
            found.setdefault(qid, {"id": qid, "text": question["text"], "group": group,
                                   "after_update": bool(question.get("after_update")), "spec": question})
    return {qid: found[qid] for qid in ids if qid in found}


def committed_tools() -> dict[str, set[str]]:
    """Plant label -> tool names of the committed servers (runs/tools-<label>.json), to mark what an update added."""
    from agent.config import systems

    found: dict[str, set[str]] = {}
    for system in systems().values():
        listing = ROOT / "runs" / f"tools-{system['label']}.json"
        if listing.is_file():
            found[system["label"]] = {tool["name"] for tool in json.loads(listing.read_text(encoding="utf-8"))["tools"]}
    return found


def clean_text(text: object, limits: dict) -> str | None:
    """A visitor's own question as one line of printable text, or None when it is too short, too long or not text."""
    if not isinstance(text, str):
        return None
    line = " ".join(text.split())
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in line):
        return None
    return line if int(limits["question_min_chars"]) <= len(line) <= int(limits["question_max_chars"]) else None


def public_event(event: dict, calls_so_far: int, output_max: int) -> dict | None:
    """One line of the agent's trace as the page sees it. None = not shown."""
    kind = event.get("event")
    if kind == "start":
        return {"type": "start", "question_id": event.get("question_id"), "question": event.get("question"),
                "model": (event.get("model") or {}).get("name")}
    if kind == "tools_list":
        return {"type": "tools", "servers": [{"label": s.get("label"), "tools": sorted(s.get("tools", [])),
                                              "server_sha256": s.get("server_sha256")} for s in event.get("servers", [])]}
    if kind == "response":
        text = [b.get("text", "") for b in event.get("content", []) if b.get("type") == "text" and b.get("text")]
        return {"type": "turn", "turn": event.get("turn"), "model": event.get("model"), "text": text,
                "usd": event.get("usd"), "usage": event.get("usage")}
    if kind == "tool_call":
        output = event.get("output", "")
        return {"type": "call", "number": calls_so_far + 1, "id": event.get("id"), "turn": event.get("turn"),
                "system": event.get("system"), "tool": str(event.get("name", "")).partition(SEP)[2] or event.get("name"),
                "input": event.get("input") or {}, "output": output[:output_max], "cut": len(output) > output_max,
                "is_error": bool(event.get("is_error")), "ms": event.get("ms")}
    if kind == "final_answer":
        return {"type": "answer", "answer": event.get("answer"), "problems": event.get("problems") or []}
    if kind == "end":
        return {"type": "end", "ok": bool(event.get("ok")), "error": event.get("error"), "usd": event.get("usd"),
                "wall_s": event.get("wall_s"), "tool_calls": event.get("tool_calls"), "usage": event.get("usage"),
                "models": event.get("models")}
    return None


def verdict(question: dict | None, trace_file: Path, plant_a_db: Path, plant_b_db: Path) -> dict:
    """The oracle's check of a finished run. A visitor's own question has no oracle: only its provenance is checked."""
    from eval.run_eval import oracle_answer

    loaded = load_trace(trace_file)
    answer, outputs = loaded["answer"], loaded["outputs"]
    if answer is None:
        return {"type": "verdict", "scored": question is not None, "answered": False}
    if question is None:
        return {"type": "verdict", "scored": False, "answered": True, "provenance": provenance(answer, outputs)}
    expected = oracle_answer(question, plant_a_db, plant_b_db)
    result = score(answer, expected, outputs)
    return {"type": "verdict", "scored": True, "answered": True, "passed": result["passed"], "correct": result["correct"],
            "fields": result["fields"], "expected": expected, "provenance": result["provenance"]}


async def run_for_real(manager: "RunManager", run: Run) -> float | None:
    """Fresh copy, fresh databases, both apps, the agent, the oracle. Returns what the run cost (None = no price known)."""
    import apps  # scripts/apps.py
    import seed  # scripts/seed.py
    from agent.config import agent_settings, systems
    from agent.loop import run_question
    from agent.mcp_client import open_toolbox
    from eval.run_eval import app_env, make_workspace, workspace_systems

    offered = manager.catalog.get(run.question_id)
    question = offered["spec"] if offered else None
    update = replay.update_for(run.question_id) if question and question.get("after_update") else None
    with tempfile.TemporaryDirectory(prefix="shortage-ask-") as tmp:
        ws = make_workspace(Path(tmp))
        if update is not None:
            replay.prepare_update(ws, update[1])
        known = workspace_systems(ws)
        dbs = {k: ws / "db" / Path(v["db"]).name for k, v in systems().items()}

        def fresh_databases() -> None:
            for key, path in dbs.items():
                seed.build(Path(known[key]["dir"]) / "seed.sql", path)

        fresh_databases()
        await manager.publish(run, {"type": "preparing", "update": update[0] if update else None})

        async def opener(stack, keys):
            return await open_toolbox(stack, keys, known=known)

        usd: float | None = 0.0
        stop_following = asyncio.Event()
        follower = asyncio.create_task(manager.follow(run, stop_following))
        try:
            await asyncio.to_thread(apps.start, None, ws, app_env(dbs))
            run.task = asyncio.create_task(run_question(
                run.question_id, run.text, manager.client(), agent_settings(), trace_dir=run.folder, opener=opener,
                label="ask-live"))
            usd = (await asyncio.wait_for(run.task, timeout=float(manager.limits.cfg["run_timeout_s"]))).usd
        except asyncio.TimeoutError:
            run.stopped = "timeout"
        except asyncio.CancelledError:
            if run.stopped is None:  # the service itself is shutting down
                raise
        finally:
            stop_following.set()
            await follower
            await asyncio.to_thread(apps.stop)
        if run.stopped is not None:
            usd = run.spent  # what its responses cost before it was stopped
            await manager.publish(run, {"type": "failed", "reason": run.stopped})
        trace_file = next(iter(sorted(run.folder.glob("ask-*.jsonl"))), None)
        if trace_file is not None:
            fresh_databases()  # the oracle reads the state the run started from
            await manager.publish(run, verdict(question, trace_file, dbs["plant_a_erp"], dbs["plant_b_inventory"]))
        return usd


class RunManager:
    def __init__(self, cfg: dict, limits: Limits, state_dir: Path, execute: Executor = run_for_real,
                 now: Callable[[], float] = time.time):
        self.cfg, self.limits, self.execute, self.now = cfg, limits, execute, now
        self.runs_dir = state_dir / "runs"
        self.catalog = catalog(cfg["questions"]["ids"])
        self.committed = committed_tools()
        self.runs: dict[str, Run] = {}
        self.waiting: deque[Run] = deque()
        self.current: Run | None = None
        self._wake = asyncio.Event()
        self._worker: asyncio.Task | None = None
        self._client = None

    def client(self):
        if self._client is None:
            import anthropic
            from agent.config import load_api_key

            self._client = anthropic.AsyncAnthropic(api_key=load_api_key())
        return self._client

    # ---- the page's side -------------------------------------------------------------------------------------------
    def offered(self) -> list[dict]:
        return [{k: v for k, v in q.items() if k != "spec"} for q in self.catalog.values()]

    def busy(self) -> int:
        return len(self.waiting) + (self.current is not None)

    def submit(self, question_id: object, text: object, ip: str) -> Run | Refusal:
        """Accept a question (it is counted against the limits now) or say why not."""
        if isinstance(question_id, str) and question_id in self.catalog:
            qid, asked = question_id, self.catalog[question_id]["text"]
        else:
            qid, asked = ADHOC, clean_text(text, self.limits.cfg)
            if asked is None:
                return Refusal("question")
        refusal = self.limits.check(ip)
        if refusal is not None:
            return refusal
        if len(self.waiting) >= int(self.limits.cfg["queue_max"]):
            return Refusal("busy", 60)
        self.prune()
        run_id = secrets.token_urlsafe(9)
        run = Run(run_id, qid, asked, self.runs_dir / run_id, self.now())
        run.folder.mkdir(parents=True, exist_ok=True)
        self.limits.admit(ip)
        self.runs[run.id] = run
        run.events.append({"type": "queued", "ahead": self.busy(), "n": 0})
        self.waiting.append(run)
        self._wake.set()
        return run

    async def wait_events(self, run: Run, after: int, wait_s: float) -> tuple[list[dict], bool]:
        """Events numbered `after` and up; waits up to `wait_s` when there are none yet and the run is not over."""
        async with run.changed:
            if len(run.events) <= after and not run.done:
                try:
                    await asyncio.wait_for(run.changed.wait(), timeout=wait_s)
                except asyncio.TimeoutError:
                    pass
            return run.events[after:], run.done

    def trace_file(self, run: Run) -> Path | None:
        return next(iter(sorted(run.folder.glob("ask-*.jsonl"))), None)

    # ---- the worker's side -----------------------------------------------------------------------------------------
    async def publish(self, run: Run, event: dict) -> None:
        async with run.changed:
            run.events.append({**event, "n": len(run.events)})
            run.changed.notify_all()

    async def follow(self, run: Run, stop: asyncio.Event) -> None:
        """Publish the agent's trace lines as they are written, until `stop` is set and the file is read to its end."""
        offset, calls = 0, 0
        output_max = int(self.limits.cfg["output_max_chars"])
        while True:
            last = stop.is_set()
            trace = self.trace_file(run)
            if trace is not None:
                with trace.open("rb") as fh:
                    fh.seek(offset)
                    chunk = fh.read()
                complete = chunk[:chunk.rfind(b"\n") + 1]
                offset += len(complete)
                for line in complete.decode("utf-8").splitlines():
                    event = public_event(json.loads(line), calls, output_max)
                    if event is None:
                        continue
                    calls += event["type"] == "call"
                    if event["type"] == "turn":
                        run.spent += float(event.get("usd") or 0.0)
                        if run.spent >= float(self.limits.cfg["usd_per_run"]) and run.task and not run.task.done():
                            run.stopped = "cost"
                            run.task.cancel()
                    if event["type"] == "tools":
                        for server in event["servers"]:
                            known = self.committed.get(server["label"])
                            server["new_tools"] = [t for t in server["tools"] if t not in known] if known else []
                    await self.publish(run, event)
            if last:
                return
            await asyncio.sleep(FOLLOW_S)

    async def start(self) -> None:
        self._worker = asyncio.create_task(self._work())

    async def stop(self) -> None:
        if self._worker is not None:
            self._worker.cancel()
            try:
                await self._worker
            except asyncio.CancelledError:
                pass

    async def _work(self) -> None:
        while True:
            if not self.waiting:
                self._wake.clear()
                await self._wake.wait()
                continue
            run = self.current = self.waiting.popleft()
            for ahead, other in enumerate(self.waiting, 1):
                await self.publish(other, {"type": "queued", "ahead": ahead})
            usd: float | None = 0.0
            try:
                usd = await self.execute(self, run)
            except Exception as exc:  # the page gets a plain reason; the detail goes to the service log
                print(f"ask run {run.id} failed: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
                usd = run.spent or None  # what its responses cost so far; nothing known = charged as the per-run cap
                await self.publish(run, {"type": "failed", "reason": "error"})
            finally:
                self.limits.spend(usd)
                self.current = None
                async with run.changed:
                    run.done = True
                    run.changed.notify_all()

    def prune(self) -> None:
        """Forget finished runs older than keep_runs_hours and delete their files."""
        cutoff = self.now() - float(self.limits.cfg["keep_runs_hours"]) * 3600
        for run_id in [k for k, r in self.runs.items() if r.done and r.created < cutoff]:
            del self.runs[run_id]
        if self.runs_dir.is_dir():
            for folder in self.runs_dir.iterdir():
                if folder.is_dir() and folder.name not in self.runs and folder.stat().st_mtime < cutoff:
                    shutil.rmtree(folder, ignore_errors=True)
