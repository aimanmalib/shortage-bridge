"""Ask it live, the service (deploy/ask/; D42): questions offered, events built from the agent's trace, the HTTP API.
The model is never asked here: runs are played by a stand-in that writes a recorded trace, line by line, where the agent
would write its own."""
from __future__ import annotations

import asyncio
import copy
import json
import tomllib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from deploy.ask import runs as runs_mod
from deploy.ask.app import create_app
from deploy.ask.limits import Limits
from deploy.ask.runs import RunManager, catalog, clean_text, public_event, verdict
from eval.oracle import seed_databases

ROOT = Path(__file__).resolve().parents[1]
CFG = tomllib.loads((ROOT / "config" / "ask.toml").read_text(encoding="utf-8"))
RECORDED = {"Q1": ROOT / "runs/final-20261201T180214Z/ask-Q1-20261201T180218798136Z.jsonl",
            "Q4": ROOT / "runs/final-20261201T180214Z/ask-Q4-20261201T182109917768Z.jsonl"}
VIA_CDN = {"x-forwarded-for": "104.16.5.5", "cf-connecting-ip": "203.0.113.7"}


async def play_recording(manager: RunManager, run) -> float | None:
    """Stand-in for the real run: the recorded trace of that question appears in the run's folder line by line."""
    source = RECORDED.get(run.question_id, RECORDED["Q1"])
    stop = asyncio.Event()
    follower = asyncio.create_task(manager.follow(run, stop))
    with (run.folder / source.name).open("w", encoding="utf-8") as fh:
        for line in source.read_text(encoding="utf-8").splitlines():
            fh.write(line + "\n")
            fh.flush()
    stop.set()
    await follower
    await manager.publish(run, {"type": "verdict", "scored": run.scored, "answered": True, "passed": True})
    return run.spent


def recorded_cost(question_id: str) -> float:
    end = json.loads(RECORDED[question_id].read_text(encoding="utf-8").splitlines()[-1])
    return float(end["usd"])


@pytest.fixture
def service(tmp_path):
    cfg = copy.deepcopy(CFG)
    cfg["limits"]["long_poll_s"] = 2
    limits = Limits(cfg["limits"], tmp_path / "usage.json", tmp_path / "STOP")
    manager = RunManager(cfg, limits, tmp_path, execute=play_recording)
    with TestClient(create_app(cfg, manager)) as client:
        yield client, manager


def follow(client: TestClient, run_id: str) -> list[dict]:
    events, after = [], 0
    for _ in range(40):
        body = client.get(f"/api/ask/runs/{run_id}/events?after={after}").json()
        events += body["events"]
        after = body["next"]
        if body["done"]:
            return events
    raise AssertionError("the run did not finish")


def test_offered_questions_are_the_eight_configured_ones_in_order():
    offered = catalog(CFG["questions"]["ids"])
    assert list(offered) == ["Q1", "Q2", "Q3", "Q4", "H1", "H2", "H3", "H4"]
    assert offered["Q4"]["after_update"] and not offered["Q1"]["after_update"]
    assert offered["Q1"]["group"] == "frozen" and offered["H1"]["group"] == "heldout"
    assert CFG["questions"]["scenario_prefix"] in offered["Q1"]["text"]


def test_a_visitors_question_is_one_printable_line_within_the_limits():
    lim = CFG["limits"]
    assert clean_text("  Which orders\n are   short today? ", lim) == "Which orders are short today?"
    assert clean_text("short?", lim) is None and clean_text("x" * (lim["question_max_chars"] + 1), lim) is None
    assert clean_text("Which orders are short\x00 today?", lim) is None and clean_text(None, lim) is None


def test_events_leave_out_reasoning_and_local_paths_and_cut_long_results():
    lines = [json.loads(line) for line in RECORDED["Q4"].read_text(encoding="utf-8").splitlines()]
    shown = [e for e in (public_event(line, 0, 200) for line in lines) if e]
    text = json.dumps(shown)
    assert "signature" not in text and "thinking" not in text and "/tmp/" not in text
    kinds = [e["type"] for e in shown]
    assert kinds[:2] == ["start", "tools"] and kinds[-1] == "end" and kinds.count("call") == 12
    tools_b = next(s for s in shown[1]["servers"] if s["label"] == "B")["tools"]
    assert "get_item_quality_holds" in tools_b and len(tools_b) == 5
    long_call = next(e for e in shown if e["type"] == "call" and e["cut"])
    assert len(long_call["output"]) == 200
    assert shown[2]["type"] == "turn" and all(isinstance(t, str) for t in shown[2]["text"])


def test_the_oracle_scores_a_prepared_question_and_only_traces_a_visitors_own(tmp_path):
    a_db, b_db = seed_databases(tmp_path)
    spec = catalog(["Q1"])["Q1"]["spec"]
    scored = verdict(spec, RECORDED["Q1"], a_db, b_db)
    assert scored["scored"] and scored["passed"] and scored["provenance"]["pct"] == 100.0 and scored["expected"]["usable_qty_ea"] == 360
    own = verdict(None, RECORDED["Q1"], a_db, b_db)
    assert own == {"type": "verdict", "scored": False, "answered": True, "provenance": scored["provenance"]}
    # The Q4 answer (180 EA, after the update) judged as Q1 (no holds visible) must not pass.
    assert verdict(spec, RECORDED["Q4"], a_db, b_db)["passed"] is False


def test_config_tells_the_page_what_it_needs_and_nothing_secret(service, monkeypatch):
    client, _ = service
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    body = client.get("/api/ask/config", headers=VIA_CDN)
    assert body.status_code == 200 and body.headers["cache-control"] == "no-store"
    data = body.json()
    assert [q["id"] for q in data["questions"]] == CFG["questions"]["ids"] and "spec" not in data["questions"][0]
    assert data["limits"]["per_ip_per_hour"] == 5 and data["remaining"] == {"open": True, "budget": True, "visitor": 5, "day": 60}
    assert data["fields"][:2] == ["plant_b_code", "usable_qty_ea"] and "evidence" not in data["fields"]
    assert "test-key-not-real" not in body.text and "trusted_proxies" not in body.text


def test_asking_a_prepared_question_streams_the_run_and_counts_it(service):
    client, manager = service
    made = client.post("/api/ask/runs", json={"question_id": "Q4"}, headers=VIA_CDN)
    assert made.status_code == 201 and made.json()["ahead"] == 0 and made.json()["remaining"]["visitor"] == 4
    events = follow(client, made.json()["run_id"])
    kinds = [e["type"] for e in events]
    assert kinds[0] == "queued" and kinds[-1] == "verdict" and kinds.count("call") == 12
    assert [e["n"] for e in events] == list(range(len(events)))
    new = next(s for e in events if e["type"] == "tools" for s in e["servers"] if s["label"] == "B")["new_tools"]
    assert new == ["get_item_quality_holds"]  # marked against the committed server's tool list
    assert manager.limits.state["usd_spent"] == pytest.approx(recorded_cost("Q4"))  # added response by response
    trace = client.get(f"/api/ask/runs/{made.json()['run_id']}/trace")
    assert trace.status_code == 200 and trace.text.splitlines()[0].startswith('{"ts"')


def test_a_visitors_own_question_runs_unscored_and_bad_input_is_refused(service):
    client, _ = service
    made = client.post("/api/ask/runs", json={"text": "Which work orders on line 2 are short this week?"}, headers=VIA_CDN)
    assert made.status_code == 201 and made.json()["question_id"] == "adhoc"
    assert follow(client, made.json()["run_id"])[-1]["scored"] is False
    for bad in ({"text": "hi"}, {"question_id": "Q9"}, {}, {"text": "x" * 5000}):
        refused = client.post("/api/ask/runs", json=bad, headers=VIA_CDN)
        assert refused.status_code == 400 and refused.json()["reason"] == "question"
    assert client.post("/api/ask/runs", content=b"[1, 2]", headers=VIA_CDN).status_code == 400
    assert client.get("/api/ask/runs/nope/events").status_code == 404
    assert client.get("/api/ask/runs/nope/trace").status_code == 404


def test_the_sixth_question_in_an_hour_is_refused_with_a_wait(service):
    client, _ = service
    for _ in range(CFG["limits"]["per_ip_per_hour"]):
        made = client.post("/api/ask/runs", json={"question_id": "Q1"}, headers=VIA_CDN)
        assert made.status_code == 201
        follow(client, made.json()["run_id"])
    refused = client.post("/api/ask/runs", json={"question_id": "Q1"}, headers=VIA_CDN)
    assert refused.status_code == 429 and refused.json()["reason"] == "visitor"
    assert int(refused.headers["retry-after"]) > 0 and refused.json()["remaining"]["visitor"] == 0
    other = client.post("/api/ask/runs", json={"question_id": "Q1"}, headers={**VIA_CDN, "cf-connecting-ip": "198.51.100.9"})
    assert other.status_code == 201


def test_closed_and_full_are_said_plainly(tmp_path):
    cfg = copy.deepcopy(CFG)
    cfg["limits"]["queue_max"] = 1
    hold = asyncio.Event()

    async def never_ends(manager, run):
        await hold.wait()
        return 0.0

    limits = Limits(cfg["limits"], tmp_path / "usage.json", tmp_path / "STOP")
    with TestClient(create_app(cfg, RunManager(cfg, limits, tmp_path, execute=never_ends))) as client:
        first = client.post("/api/ask/runs", json={"question_id": "Q1"}, headers=VIA_CDN)
        for _ in range(50):  # until the worker has taken the first question
            if client.get("/api/ask/config").json()["busy"] == 1 and first.status_code == 201:
                break
        second = client.post("/api/ask/runs", json={"question_id": "Q2"}, headers=VIA_CDN)
        assert second.status_code == 201 and second.json()["ahead"] == 1
        third = client.post("/api/ask/runs", json={"question_id": "Q3"}, headers=VIA_CDN)
        assert third.status_code == 429 and third.json()["reason"] == "busy"
        (tmp_path / "STOP").write_text("")
        closed = client.post("/api/ask/runs", json={"question_id": "Q3"}, headers=VIA_CDN)
        assert closed.status_code == 429 and closed.json()["reason"] == "closed"
        health = client.get("/api/ask/health").json()
        assert health["ok"] is True and health["open"] is False and set(health) == {"ok", "open", "budget", "day", "spent_share", "failing"}
        hold.set()


def broken_service(tmp_path, execute, **limits_override):
    cfg = copy.deepcopy(CFG)
    cfg["limits"].update(long_poll_s=2, **limits_override)
    limits = Limits(cfg["limits"], tmp_path / "usage.json", tmp_path / "STOP")
    manager = RunManager(cfg, limits, tmp_path, execute=execute)
    return cfg, limits, manager


def test_a_run_that_breaks_before_any_response_is_reported_and_costs_nothing(tmp_path):
    async def breaks(manager, run):
        raise RuntimeError("model unreachable")

    cfg, limits, manager = broken_service(tmp_path, breaks)
    with TestClient(create_app(cfg, manager)) as client:
        first = follow(client, client.post("/api/ask/runs", json={"question_id": "Q1"}, headers=VIA_CDN).json()["run_id"])
        assert client.get("/api/ask/health").json()["failing"] is False  # one broken run is not a pattern
        follow(client, client.post("/api/ask/runs", json={"question_id": "Q1"}, headers=VIA_CDN).json()["run_id"])
        assert client.get("/api/ask/health").json()["failing"] is True
    assert first[-1] == {"type": "failed", "reason": "error", "n": 1}
    assert "model unreachable" not in json.dumps(first)
    assert limits.state["usd_spent"] == 0.0


def test_a_run_cut_short_has_already_been_charged_for_its_responses(tmp_path):
    async def dies_late(manager, run):
        await play_recording(manager, run)
        raise RuntimeError("container going down")

    cfg, limits, manager = broken_service(tmp_path, dies_late)
    with TestClient(create_app(cfg, manager)) as client:
        follow(client, client.post("/api/ask/runs", json={"question_id": "Q1"}, headers=VIA_CDN).json()["run_id"])
    assert limits.state["usd_spent"] == pytest.approx(recorded_cost("Q1"))  # not 0 and not the cap


def test_the_budget_keeps_room_for_runs_already_admitted(tmp_path):
    hold = asyncio.Event()

    async def never_ends(manager, run):
        await hold.wait()
        return 0.0

    cfg, limits, manager = broken_service(tmp_path, never_ends)
    limits.spend(cfg["limits"]["usd_total"] - 1.5 * cfg["limits"]["usd_per_run"])  # room for one run, not for two
    with TestClient(create_app(cfg, manager)) as client:
        assert client.post("/api/ask/runs", json={"question_id": "Q1"}, headers=VIA_CDN).status_code == 201
        second = client.post("/api/ask/runs", json={"question_id": "Q2"}, headers=VIA_CDN)
        assert second.status_code == 429 and second.json()["reason"] == "budget"
        assert client.get("/api/ask/health").json()["budget"] is False
        hold.set()


def test_one_failed_write_of_the_counter_does_not_stop_later_questions(tmp_path, monkeypatch):
    cfg, limits, manager = broken_service(tmp_path, play_recording)
    real, calls = limits.spend, {"n": 0}

    def flaky(usd):
        calls["n"] += 1
        if calls["n"] <= 3:
            raise OSError("No space left on device")
        real(usd)

    monkeypatch.setattr(limits, "spend", flaky)
    with TestClient(create_app(cfg, manager)) as client:
        first = follow(client, client.post("/api/ask/runs", json={"question_id": "Q1"}, headers=VIA_CDN).json()["run_id"])
        second = follow(client, client.post("/api/ask/runs", json={"question_id": "Q4"}, headers=VIA_CDN).json()["run_id"])
        assert client.get("/api/ask/health").json()["ok"] is True
    assert first[-1]["type"] == "verdict" and second[-1]["type"] == "verdict"


def test_a_finished_run_is_still_readable_after_a_restart_and_its_trace_hides_local_detail(tmp_path):
    cfg, limits, manager = broken_service(tmp_path, play_recording)
    with TestClient(create_app(cfg, manager)) as client:
        run_id = client.post("/api/ask/runs", json={"question_id": "Q4"}, headers=VIA_CDN).json()["run_id"]
        before = follow(client, run_id)
    again = RunManager(cfg, Limits(cfg["limits"], tmp_path / "usage.json", tmp_path / "STOP"), tmp_path, execute=play_recording)
    with TestClient(create_app(cfg, again)) as client:
        body = client.get(f"/api/ask/runs/{run_id}/events?after=0").json()
        assert body["done"] is True and body["events"] == before
        trace = client.get(f"/api/ask/runs/{run_id}/trace").text
        assert "/tmp/" not in trace and '"server": "systems/plant-b-inventory/synapse_auto_server.py"' in trace
        for odd in ("..", "../usage", "a" * 40, "x.y"):
            assert client.get(f"/api/ask/runs/{odd}/events").status_code == 404
    # A run the service was stopped in the middle of: no end marker, so it is shown as failed, not as still running.
    (tmp_path / "runs" / run_id / "done").unlink()
    cut = RunManager(cfg, limits, tmp_path, execute=play_recording).get(run_id)
    assert cut.done and cut.events[-1]["type"] == "failed"


def test_only_small_json_from_this_site_is_accepted(service):
    client, _ = service
    ok = {"question_id": "Q1"}
    assert client.post("/api/ask/runs", content=json.dumps(ok), headers={**VIA_CDN, "content-type": "text/plain"}).status_code == 400
    assert client.post("/api/ask/runs", json=ok, headers={**VIA_CDN, "origin": "https://evil.example"}).status_code == 400
    assert client.post("/api/ask/runs", json={"text": "x" * 5000}, headers=VIA_CDN).status_code == 400
    same = client.post("/api/ask/runs", json=ok, headers={**VIA_CDN, "origin": "http://testserver"})
    assert same.status_code == 201
    follow(client, same.json()["run_id"])


def test_an_error_reaches_the_page_as_its_kind_only():
    shown = public_event({"event": "end", "ok": False, "error": "AuthenticationError: invalid x-api-key (request_id req_123)"}, 0, 100)
    assert shown["error"] == "AuthenticationError"
    assert public_event({"event": "end", "ok": True, "error": None}, 0, 100)["error"] is None


def test_a_run_whose_responses_pass_the_per_run_cap_is_stopped(tmp_path):
    cfg = copy.deepcopy(CFG)
    cfg["limits"].update(long_poll_s=2, usd_per_run=0.05)  # the recorded Q4 run cost about 0.28
    seen = {}

    async def dear(manager, run):
        run.task = asyncio.create_task(asyncio.sleep(60))  # stands for the agent loop, still working
        await play_recording(manager, run)
        seen.update(cancelled=run.task.cancelled() or run.task.cancelling() > 0, stopped=run.stopped, spent=run.spent)
        return run.spent

    limits = Limits(cfg["limits"], tmp_path / "usage.json", tmp_path / "STOP")
    with TestClient(create_app(cfg, RunManager(cfg, limits, tmp_path, execute=dear))) as client:
        follow(client, client.post("/api/ask/runs", json={"question_id": "Q4"}, headers=VIA_CDN).json()["run_id"])
    assert seen["stopped"] == "cost" and seen["cancelled"] and seen["spent"] >= 0.05
    assert limits.state["usd_spent"] == pytest.approx(seen["spent"])


def test_the_real_run_is_the_same_loop_and_oracle_as_the_evaluation():
    source = Path(runs_mod.__file__).read_text(encoding="utf-8")
    for name in ("run_question", "make_workspace", "prepare_update", "oracle_answer", "open_toolbox"):
        assert name in source, name
    assert "wait_for(" in source and "apps.stop" in source
