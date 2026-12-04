"""Path arguments are identifiers (D43): the generated servers write them into the URL as they are, so the MCP client
refuses anything that could walk to another route. No plant app is started; the real servers are opened over stdio only
to show that a refused call never reaches them."""
from __future__ import annotations

import asyncio
import json
import sys
from contextlib import AsyncExitStack
from pathlib import Path

import pytest

from agent.mcp_client import REFUSED, SEP, Toolbox, open_toolbox, path_arguments, unsafe_path_values

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import apps  # noqa: E402  scripts/apps.py

SERVERS = {"A": ROOT / "systems/plant-a-erp/synapse_auto_server.py", "B": ROOT / "systems/plant-b-inventory/synapse_auto_server.py",
           "B after the update": ROOT / "runs/servers/plant-b-inventory-after-quality-holds.py"}


def test_every_path_placeholder_in_the_generated_servers_is_found():
    found = {label: path_arguments(path.read_text(encoding="utf-8")) for label, path in SERVERS.items()}
    assert found["A"]["get_part_with_stock"] == {"part_no"} and found["A"]["get_work_order_shortages"] == {"wo_id"}
    assert found["A"]["create_transfer_request"] == set() and found["A"]["list_work_orders"] == set()
    assert found["B"]["get_item_stock"] == {"code"} and found["B after the update"]["get_item_quality_holds"] == {"code"}
    for label, path in SERVERS.items():
        text = path.read_text(encoding="utf-8")
        url_lines = [line for line in text.splitlines() if line.strip().startswith("url = f")]
        assert len(found[label]) == text.count("@mcp.tool(") == len(url_lines), label   # every tool's URL line was read
        in_urls = sum(line.count("{") - 1 for line in url_lines)                         # all but the base-URL brace
        assert sum(len(v) for v in found[label].values()) == in_urls, label


@pytest.mark.parametrize("value", ["../admin/audit-log", "../admin/stats?x=", "a/b", "KB-1?x=1", "KB-1#x", "%2e%2e", "..", ".",
                                   "", "KB 1", "KB-1\\\\x", ["KB-1"], {"a": 1}, True])
def test_a_value_that_is_not_a_plain_identifier_is_refused(value):
    assert unsafe_path_values({"code": value}, {"code"}) == ["code"]


@pytest.mark.parametrize("value", ["BRK-PIS-2210", "WO-24117", "KB-30588", "L-2611-0412", "v1.2_x~y", 7])
def test_plain_identifiers_pass_and_other_arguments_are_not_touched(value):
    assert unsafe_path_values({"code": value, "note": "15 BX / 180 EA, see ../x?"}, {"code"}) == []
    assert unsafe_path_values({}, {"code"}) == []  # a missing argument is the server's to refuse


def test_a_refused_call_never_reaches_the_server():
    class Unreachable:
        async def call_tool(self, *_):
            raise AssertionError("the server was called")

    box = Toolbox(sessions={"A": Unreachable()}, path_args={f"A{SEP}get_part_with_stock": {"part_no"}})
    done = asyncio.run(box.call("c1", f"A{SEP}get_part_with_stock", {"part_no": "../admin/audit-log"}))
    assert done.is_error and done.output == f"argument part_no {REFUSED}" and done.system == "A"


def test_the_real_servers_are_opened_with_their_path_arguments_guarded():
    async def attempt():
        async with AsyncExitStack() as stack:
            box = await open_toolbox(stack)
            refused = [await box.call("c", name, {arg: "../admin/audit-log"})
                       for name, args in sorted(box.path_args.items()) for arg in sorted(args)]
            return box.path_args, refused

    path_args, refused = asyncio.run(attempt())
    assert path_args[f"A{SEP}get_cross_references"] == {"part_no"} and path_args[f"B{SEP}get_item_reservations"] == {"code"}
    assert len(refused) == 6 and all(r.is_error and REFUSED in r.output and r.ms == 0 for r in refused)


def test_no_recorded_tool_call_would_have_been_refused():
    """The guard changes nothing the evaluation did: every call in every committed trace still passes."""
    guarded: dict[str, set[str]] = {}
    for label, path in SERVERS.items():
        for tool, names in path_arguments(path.read_text(encoding="utf-8")).items():
            guarded.setdefault(f"{label[0]}{SEP}{tool}", set()).update(names)
    calls = 0
    for trace in sorted((ROOT / "runs").rglob("*.jsonl")):
        for line in trace.read_text(encoding="utf-8").splitlines():
            if '"tool_call"' not in line:
                continue
            event = json.loads(line)
            if event.get("event") == "tool_call":
                calls += 1
                assert unsafe_path_values(event.get("input") or {}, guarded.get(event["name"], set())) == [], (trace.name, event["input"])
    assert calls > 2000


def test_plant_apps_are_started_without_credentials(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    monkeypatch.setenv("SOME_TOKEN", "t")
    monkeypatch.setenv("PLAIN_SETTING", "kept")
    env = apps.app_environment({"PLANT_A_DB": "/tmp/a.sqlite"})
    assert "ANTHROPIC_API_KEY" not in env and "SOME_TOKEN" not in env
    assert env["PLAIN_SETTING"] == "kept" and env["PLANT_A_DB"] == "/tmp/a.sqlite" and "PATH" in env
