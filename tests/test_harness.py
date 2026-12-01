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


@pytest.mark.parametrize("update", ["quality-holds", "inbound"])
def test_each_live_update_adds_one_tool_to_plant_b_only(update):
    assert check_update.added_per_label(update) == {"A": 0, "B": 1}


def test_no_update_means_no_tool_may_appear():
    assert check_update.added_per_label(None) == {"A": 0, "B": 0}
    assert check_update.compare(SNAP, SNAP, check_update.added_per_label(None)) == []
    gained = {**SNAP, "tools": {"A": ["x"], "B": ["p", "q", "r"]}}
    assert check_update.compare(SNAP, gained, {"A": 0, "B": 0}), "a build without --discover must not pass with a new tool"


def test_update_check_wants_exactly_one_tool_per_endpoint():
    two = {**SNAP, "tools": {"A": ["x"], "B": ["p", "q", "r", "s"]}}
    assert check_update.compare(SNAP, two, {"A": 0, "B": 1})


def test_endpoint_list_adds_only_the_named_update_to_its_own_system():
    known = build_servers.systems()
    b, a = known["plant_b_inventory"], known["plant_a_erp"]
    assert build_servers.endpoint_list(b, None) == b["exposed"]
    assert build_servers.endpoint_list(b, "inbound") == b["exposed"] + ["GET /api/items/{code}/inbound"]
    assert build_servers.endpoint_list(b, "quality-holds")[-1] == "GET /api/items/{code}/quality-holds"
    assert build_servers.endpoint_list(a, "inbound") == a["exposed"]


def test_live_update_flag_defaults_to_the_first_update_and_rejects_unknown_ones(capsys):
    assert build_servers.main(["plant_b_inventory", "--live-update", "--dry-run"]) == 0
    assert "quality-holds" in capsys.readouterr().out
    assert build_servers.main(["plant_b_inventory", "--live-update", "nope", "--dry-run"]) == 2


FAKE_SYNAPSE = """#!/bin/sh
# Stand-in for Synapse CLI 0.1.9 in a folder whose scan cache predates the patch (docs/SYNAPSE-FIELD-NOTES.md, note 8).
case " $* " in
  *" --discover "*) echo "  Output      synapse_auto_server_2.py"; echo rebuilt > synapse_auto_server_2.py ;;
  *) echo "  No detected endpoint matches: GET /api/items/{code}/inbound"; exit 1 ;;
esac
"""


def fake_synapse_root(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "synapse").write_text(FAKE_SYNAPSE)
    (bin_dir / "synapse").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-used")
    root = tmp_path / "ws"
    folder = root / "systems" / "plant-b-inventory"
    folder.mkdir(parents=True)
    (folder / SERVER).write_text("committed")
    return root, folder


def test_build_without_discover_keeps_the_server_and_fails(tmp_path, monkeypatch, capsys):
    root, folder = fake_synapse_root(tmp_path, monkeypatch)
    assert build_servers.main(["plant_b_inventory", "--live-update", "inbound", "--root", str(root)]) == 1
    assert "No detected endpoint matches" in capsys.readouterr().out
    assert (folder / SERVER).read_text() == "committed"


def test_build_with_discover_replaces_the_server_at_the_same_path(tmp_path, monkeypatch):
    root, folder = fake_synapse_root(tmp_path, monkeypatch)
    assert build_servers.main(["plant_b_inventory", "--live-update", "inbound", "--discover", "--root", str(root)]) == 0
    assert (folder / SERVER).read_text() == "rebuilt\n"
    assert sorted(p.name for p in folder.iterdir()) == [SERVER]


def test_live_update_script_builds_without_discover_before_with_it():
    text = (ROOT / "demo" / "live_update.sh").read_text()
    without = text.index('bash scripts/build_servers.sh "$SYSTEM" --live-update "$NAME"; then')
    with_discover = text.index('bash scripts/build_servers.sh "$SYSTEM" --live-update "$NAME" --discover')
    strict = text.index('check_update.py compare "$before" "$NAME"')
    assert without < with_discover < strict
    assert "WITHOUT --discover" in text and "live_updates.py applied" in text


def test_reset_undoes_every_applied_update_and_reseeds_when_asked():
    text = (ROOT / "demo" / "reset.sh").read_text()
    assert "live_updates.py applied" in text and 'git apply -R "$PATCH"' in text
    assert "scripts/seed.sh" in text and "baseline_sha256.txt" in text


@pytest.mark.parametrize("script", ["run.sh", "live_update.sh", "reset.sh", "common.sh"])
def test_demo_scripts_parse_and_never_kill_by_name(script):
    path = ROOT / "demo" / script
    subprocess.run(["bash", "-n", str(path)], check=True)
    text = path.read_text()
    assert "pkill" not in text and "killall" not in text
