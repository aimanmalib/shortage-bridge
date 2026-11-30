"""Demo and eval plumbing (PRD §4.5-4.6, K8): no network, no LLM, no plant apps started."""
from __future__ import annotations

import json
import subprocess
import sys

import pytest

from plant_b_fixture import ROOT

sys.path.insert(0, str(ROOT / "scripts"))

import build_servers  # noqa: E402
import check_update  # noqa: E402
from eval import run_eval  # noqa: E402

SERVER = build_servers.SERVER_FILE


def test_rebuild_is_moved_over_the_original_server_path(tmp_path):
    (tmp_path / SERVER).write_text("old")
    before = {p.name for p in tmp_path.glob("synapse_auto_server*.py")}
    (tmp_path / "synapse_auto_server_2.py").write_text("new")
    assert build_servers.keep_server_path(tmp_path, before) == "synapse_auto_server_2.py"
    assert (tmp_path / SERVER).read_text() == "new"
    assert sorted(p.name for p in tmp_path.iterdir()) == [SERVER]


def test_no_new_server_file_leaves_everything(tmp_path):
    (tmp_path / SERVER).write_text("old")
    (tmp_path / "synapse_auto_server_3.py").write_text("someone else's")
    before = {p.name for p in tmp_path.iterdir()}
    assert build_servers.keep_server_path(tmp_path, before) is None
    assert (tmp_path / SERVER).read_text() == "old"


def test_ablation_command_uses_synapse_all_endpoints():
    cmd = build_servers.command(None, discover=True)
    assert "--all-endpoints" in cmd and "--endpoints" not in cmd and "--discover" in cmd
    picked = build_servers.command(["GET /lanes"], discover=False)
    assert "--all-endpoints" not in picked and picked[picked.index("--endpoints") + 1] == "GET /lanes"


def test_build_report_hides_local_paths(capsys):
    build_servers.report(f"  ✓  Output {ROOT}/systems/x/synapse_auto_server_2.py\nnoise line\n", failed=False)
    out = capsys.readouterr().out
    assert str(ROOT) not in out and "noise line" not in out and "./systems/x" in out


def test_write_tools_reads_the_http_method_of_each_generated_tool():
    plant_a = run_eval.write_tools(ROOT / "systems" / "plant-a-erp" / SERVER)
    plant_b = run_eval.write_tools(ROOT / "systems" / "plant-b-inventory" / SERVER)
    assert plant_a == {"create_transfer_request"}
    assert plant_b == set()


def test_write_tools_flags_delete(tmp_path):
    server = tmp_path / SERVER
    server.write_text('@mcp.tool(name="drop_lot", description="x")\ndef drop_lot():\n    requests.delete(url)\n'
                      '@mcp.tool(name="read", description="y")\ndef read():\n    requests.get(url)\n')
    assert run_eval.write_tools(server) == {"drop_lot"}


def test_write_calls_counts_only_writing_tools_of_the_right_plant(tmp_path):
    trace = tmp_path / "t.jsonl"
    events = [{"event": "start"}, {"event": "tool_call", "name": "A__create_transfer_request"},
              {"event": "tool_call", "name": "B__create_transfer_request"}, {"event": "tool_call", "name": "A__list_lanes"}]
    trace.write_text("\n".join(json.dumps(e) for e in events) + "\n")
    assert run_eval.write_calls(trace, {"A": {"create_transfer_request"}, "B": set()}) == 1


def test_budget_stops_before_a_run_could_pass_the_cap():
    budget = run_eval.Budget(1.0)
    assert budget.allows_next()
    budget.add(0.4)
    assert budget.allows_next()  # 0.4 spent + 0.4 worst <= 1.0
    budget.add(0.4)
    assert not budget.allows_next()  # 0.8 + 0.4 > 1.0
    unpriced = run_eval.Budget(1.0)
    unpriced.add(0.3)
    unpriced.add(None)  # charged as the worst run so far
    assert unpriced.spent == pytest.approx(0.6)


def test_workspace_copies_servers_and_config_but_no_databases(tmp_path):
    ws = run_eval.make_workspace(tmp_path / "ws")
    assert (ws / "config" / "ports.toml").is_file()
    assert (ws / "systems" / "plant-b-inventory" / SERVER).is_file()
    assert not list(ws.rglob("*.sqlite")) and not list(ws.rglob("__pycache__")) and not list(ws.rglob("discover"))
    known = run_eval.workspace_systems(ws)
    assert all(v["dir"].startswith(str(ws)) for v in known.values())


def test_live_update_patch_applies_inside_a_workspace(tmp_path):
    ws = run_eval.make_workspace(tmp_path / "ws")
    subprocess.run(["git", "apply", str(run_eval.PATCH)], cwd=ws, check=True)
    assert "quality-holds" in (ws / "systems" / "plant-b-inventory" / "app.py").read_text()
    assert "quality-holds" not in (ROOT / "systems" / "plant-b-inventory" / "app.py").read_text()


def _row(qid, passed, models, usd=0.2):
    return {"question_id": qid, "passed": passed, "correct": passed, "provenance_pct": 100.0 if passed else 50.0,
            "models": models, "usd": usd, "input_tokens": 10, "output_tokens": 5, "wall_s": 30.0, "write_calls": 0}


def test_summary_reports_other_models_apart_and_the_real_n():
    budget = run_eval.Budget(5.0)
    rows = [_row("Q1", True, ["m"]), _row("Q1", False, ["other"]), _row("Q1", True, ["m"])]
    summary = run_eval.summarise(rows, {"Q1": 4}, budget, "m")
    q1 = summary["questions"]["Q1"]
    assert (q1["planned"], q1["done"], q1["runs_primary_model"], q1["passed"]) == (4, 3, 2, 2)
    assert q1["other_models"] == {"other": 1}
    assert summary["stopped_by_budget"] is True


SNAP = {"client_config_sha256": "abc", "servers": {"A": "a/s.py", "B": "b/s.py"},
        "tools": {"A": ["x"], "B": ["p", "q"]}}


def test_update_check_passes_when_only_plant_b_gains_its_tool():
    after = {**SNAP, "tools": {"A": ["x"], "B": ["p", "q", "r"]}}
    assert check_update.compare(SNAP, after, {"A": 0, "B": 1}) == []


@pytest.mark.parametrize("change", [
    {"tools": {"A": ["x"], "B": ["p", "q"]}},                     # discover added nothing
    {"tools": {"A": ["x"], "B": ["p", "r", "s"]}},                # an old tool vanished
    {"servers": {"A": "a/s.py", "B": "b/s_2.py"}, "tools": {"A": ["x"], "B": ["p", "q", "r"]}},  # new server path
    {"client_config_sha256": "def", "tools": {"A": ["x"], "B": ["p", "q", "r"]}},               # client changed
])
def test_update_check_fails_on_each_broken_promise(change):
    assert check_update.compare(SNAP, {**SNAP, **change}, {"A": 0, "B": 1})


def test_live_update_adds_one_endpoint_per_config():
    assert check_update.added_per_label() == {"A": 0, "B": 1}


@pytest.mark.parametrize("script", ["run.sh", "live_update.sh", "reset.sh", "common.sh"])
def test_demo_scripts_parse_and_never_kill_by_name(script):
    path = ROOT / "demo" / script
    subprocess.run(["bash", "-n", str(path)], check=True)
    text = path.read_text()
    assert "pkill" not in text and "killall" not in text
