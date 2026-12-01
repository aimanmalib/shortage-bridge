"""Agent unit tests: fake MCP toolbox and fake Anthropic client, so no network and no model call (PRD §4.4, K5, K8, K9)."""
from __future__ import annotations

import asyncio
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent import loop, schema  # noqa: E402
from agent.config import agent_settings, load_api_key  # noqa: E402
from agent.mcp_client import ToolCall, Toolbox, open_toolbox, to_api_tool  # noqa: E402

PRD_FIELDS = {"plant_b_code", "usable_qty_ea", "lots", "bins", "eta", "excluded", "covered_work_orders", "evidence",
              "narrative"}
SETTINGS = agent_settings()
FINAL = SETTINGS["tools"]["final_answer_tool"]


class Block:
    def __init__(self, **fields):
        self.__dict__.update(fields)

    def model_dump(self, **_):
        return dict(self.__dict__)


class Usage:
    def __init__(self, i=100, o=50):
        self.input_tokens, self.output_tokens = i, o
        self.cache_creation_input_tokens = self.cache_read_input_tokens = 0


class Response:
    def __init__(self, content, stop_reason="tool_use", model=None):
        self.content, self.stop_reason = content, stop_reason
        self.model = model or SETTINGS["model"]["name"]
        self.usage = Usage()


class FakeClient:
    """Replays scripted responses and keeps every request it was sent."""

    def __init__(self, responses):
        self.responses, self.requests = list(responses), []
        self.beta = self
        self.messages = self

    async def create(self, **kwargs):
        self.requests.append({**kwargs, "messages": list(kwargs["messages"])})
        return self.responses.pop(0)


class FakeBox(Toolbox):
    async def call(self, call_id, name, args):
        return ToolCall(call_id, name, name.split("__")[0], args, json.dumps({"boxes": 7, "boxQty": 12}), False, 1)


def make_opener(tool_sets):
    """Opener that hands out a new toolbox per question; counts how often tools were listed."""
    state = {"opens": 0}

    async def opener(stack, keys=None):
        tools = tool_sets[min(state["opens"], len(tool_sets) - 1)]
        state["opens"] += 1
        box = FakeBox(sessions={"A": None, "B": None},
                      tools=[{"name": n, "description": "", "input_schema": {"type": "object", "properties": {}}}
                             for n in tools])
        box.listing = [{"system": "fake", "tools": tools}]
        return box
    return opener, state


def good_answer(call_id="call_1"):
    return {"plant_b_code": "KB-1", "usable_qty_ea": 84, "lots": ["L1"], "bins": ["R1-01"],
            "eta": "2026-12-08T05:00:00+08:00", "excluded": [], "covered_work_orders": ["WO-1"],
            "evidence": [{"field": f, "tool_call_id": call_id} for f in ("plant_b_code", "usable_qty_ea", "lots[0]", "bins[0]",
                                                                         "eta")],
            "narrative": "Seven boxes cover it."}


def bare_answer():
    """An answer with no value to cite: nothing found, so no evidence is needed."""
    return {"plant_b_code": None, "usable_qty_ea": None, "lots": [], "bins": [], "eta": None, "excluded": [],
            "covered_work_orders": [], "evidence": [], "narrative": "No usable stock found."}


def tool_use(call_id, name, args=None):
    return Block(type="tool_use", id=call_id, name=name, input=args or {})


def run(client, opener, tmp_path, qid="Q1"):
    return asyncio.run(loop.run_question(qid, "question?", client, SETTINGS, trace_dir=tmp_path, opener=opener))


def walk_objects(node):
    if isinstance(node, dict):
        if node.get("type") == "object":
            yield node
        for value in node.values():
            yield from walk_objects(value)
    elif isinstance(node, list):
        for value in node:
            yield from walk_objects(value)


def test_final_answer_schema_is_strict_and_matches_prd():
    tool = schema.final_answer_tool(FINAL, strict=True)
    assert tool["strict"] is True
    assert set(tool["input_schema"]["properties"]) == PRD_FIELDS
    objects = list(walk_objects(tool["input_schema"]))
    assert len(objects) == 3  # the answer, excluded[] items, evidence[] items
    for obj in objects:
        assert obj["additionalProperties"] is False
        assert set(obj["required"]) == set(obj["properties"])


def test_answer_problems_flags_unknown_evidence_and_long_narrative():
    answer = good_answer("call_x")
    assert schema.answer_problems(good_answer(), {"call_1"}) == []
    assert "unknown tool call call_x" in schema.answer_problems(answer, {"call_1"})[0]
    answer = good_answer()
    answer["narrative"] = "word " * (schema.NARRATIVE_MAX_WORDS + 1)
    assert "narrative" in schema.answer_problems(answer, {"call_1"})[0]


def test_values_without_evidence_are_rejected():
    """Regression: the first live Q1 run returned correct values with evidence [] (D9)."""
    answer = {**good_answer(), "evidence": []}
    problems = schema.answer_problems(answer, {"call_1"})
    assert {p.split()[0] for p in problems} == set(schema.CITED_WHEN_SET)
    assert schema.answer_problems(bare_answer(), set()) == []


def test_prompt_v2_names_no_endpoint_and_schema_keeps_used_lots_out_of_excluded():
    """D22: the prompt states a general rule instead of naming the quality-hold endpoint the live update adds."""
    prompt = (ROOT / "config" / "system_prompt.md").read_text().lower()
    assert "quality hold" not in prompt and "hold" not in prompt
    assert "reported as unavailable by any tool" in prompt
    excluded = schema.final_answer_tool(FINAL, strict=True)["input_schema"]["properties"]["excluded"]["description"]
    assert "never listed here" in excluded and "reserved" in excluded


def test_request_uses_config_model_effort_auto_choice_and_fallback():
    kwargs = loop.request_kwargs(SETTINGS, "sys", [], [])
    assert kwargs["model"] == SETTINGS["model"]["name"]
    assert kwargs["output_config"] == {"effort": SETTINGS["model"]["effort"]}
    assert kwargs["tool_choice"] == {"type": "auto"}
    assert "thinking" not in kwargs  # adaptive thinking left at the model default
    assert kwargs["betas"] == [SETTINGS["fallback"]["beta"]] and kwargs["fallbacks"] == "default"


def test_loop_calls_tools_then_accepts_final_answer(tmp_path):
    client = FakeClient([Response([tool_use("call_1", "B__get_item_stock", {"code": "KB-1"})]),
                         Response([tool_use("fin_1", FINAL, good_answer())])])
    opener, _ = make_opener([["A__get_part_details", "B__get_item_stock"]])
    result = run(client, opener, tmp_path)
    assert result.ok and result.answer["usable_qty_ea"] == 84
    assert result.tool_calls == 1 and result.usage["input_tokens"] == 200
    assert result.usd == pytest.approx(2 * (100 * 4.0 + 50 * 20.0) / 1e6)
    second = client.requests[1]["messages"]
    reply = second[-1]["content"][0]
    assert reply["tool_use_id"] == "call_1"  # tool results go back in one user message
    assert reply["content"].startswith(loop.CALL_ID_PREFIX + "call_1\n")  # the model can see what to cite
    events = [json.loads(line)["event"] for line in Path(tmp_path / Path(result.trace).name).read_text().splitlines()]
    assert events == ["start", "tools_list", "response", "tool_call", "response", "final_answer", "end"]


def test_tools_are_listed_again_for_every_question(tmp_path):
    before, after = ["B__get_item_stock"], ["B__get_item_stock", "B__get_item_quality_holds"]
    opener, state = make_opener([before, after])
    for qid in ("Q1", "Q4"):
        client = FakeClient([Response([tool_use("fin", FINAL, bare_answer())])])
        run(client, opener, tmp_path, qid)
        sent = [t["name"] for t in client.requests[0]["tools"]]
    assert state["opens"] == 2
    assert "B__get_item_quality_holds" in sent and FINAL in sent  # the new tool reached the model, no client change


def test_evidence_citing_a_call_that_never_happened_is_sent_back(tmp_path):
    client = FakeClient([Response([tool_use("call_1", "A__get_part_details")]),
                         Response([tool_use("fin_1", FINAL, good_answer("call_404"))]),
                         Response([tool_use("fin_2", FINAL, good_answer())])])
    opener, _ = make_opener([["A__get_part_details"]])
    result = run(client, opener, tmp_path)
    assert result.ok
    rejected = client.requests[2]["messages"][-1]["content"][0]
    assert rejected["is_error"] and "call_404" in rejected["content"]


def test_model_that_stops_without_final_answer_is_nudged(tmp_path):
    client = FakeClient([Response([Block(type="text", text="Done.")], stop_reason="end_turn"),
                         Response([tool_use("fin", FINAL, bare_answer())])])
    opener, _ = make_opener([["A__get_part_details"]])
    result = run(client, opener, tmp_path)
    assert result.ok
    assert client.requests[1]["messages"][-1] == {"role": "user", "content": SETTINGS["prompt"]["nudge"]}


def test_refusal_and_other_model_are_recorded(tmp_path):
    client = FakeClient([Response([], stop_reason="refusal", model="claude-other")])
    opener, _ = make_opener([["A__get_part_details"]])
    result = run(client, opener, tmp_path)
    assert not result.ok and result.error == "refusal"
    assert result.models == ["claude-other"] and result.usd is None  # unpriced model is reported, not guessed


def test_trace_never_holds_the_api_key(tmp_path, monkeypatch):
    secret = "sk-ant-test-" + "x" * 20
    monkeypatch.setenv("ANTHROPIC_API_KEY", secret)
    assert load_api_key() == secret
    client = FakeClient([Response([tool_use("fin", FINAL, bare_answer())])])
    opener, _ = make_opener([["A__get_part_details"]])
    result = run(client, opener, tmp_path)
    assert secret not in (tmp_path / Path(result.trace).name).read_text()


def test_api_key_falls_back_to_env_file(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    env = tmp_path / ".env"
    env.write_text("SYNAPSE_TELEMETRY=0\nANTHROPIC_API_KEY=abc123\n")
    assert load_api_key(env) == "abc123"
    assert load_api_key(tmp_path / "missing") is None


def test_agent_keeps_no_database_or_cache():
    pattern = re.compile(r"sqlite|shelve|pickle|lru_cache|functools\.cache|redis|diskcache|\.db\b")
    hits = [f"{p.name}:{n}" for p in (ROOT / "agent").glob("*.py")
            for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if pattern.search(line)]
    assert hits == []


def test_real_servers_reach_the_model_with_plant_prefixes():
    """Opens the two generated servers over stdio (listing needs no running app) and checks what the model would see."""
    async def listed():
        from contextlib import AsyncExitStack
        async with AsyncExitStack() as stack:
            box = await open_toolbox(stack)
            return [t["name"] for t in box.tools], box.listing
    names, listing = asyncio.run(listed())
    for entry in listing:
        recorded = json.loads((ROOT / "runs" / f"tools-{entry['label']}.json").read_text())
        assert entry["tools"] == [t["name"] for t in recorded["tools"]]
        assert entry["server_sha256"] == recorded["server_sha256"]
    assert all(re.fullmatch(r"[AB]__[a-z_]+", n) for n in names)
    assert not [n for n in names if re.search(r"release|delete|adjust|admin|lot", n)]


def test_to_api_tool_adds_object_type_and_label():
    class T:
        name, description, inputSchema = "list_items", "Items.", {"properties": {}}
    tool = to_api_tool("B", T())
    assert tool["name"] == "B__list_items" and tool["input_schema"]["type"] == "object"
    assert tool["description"].startswith("[plant B]")


def test_progress_prints_one_line_per_tool_call_without_changing_the_trace(tmp_path):
    client = FakeClient([Response([tool_use("call_1", "B__get_item_stock", {"code": "KB-1"})]),
                         Response([tool_use("fin_1", FINAL, good_answer())])])
    opener, _ = make_opener([["A__get_part_details", "B__get_item_stock"]])
    lines: list[str] = []
    result = asyncio.run(loop.run_question("Q1", "question?", client, SETTINGS, trace_dir=tmp_path, opener=opener,
                                           progress=lines.append))
    assert result.ok
    assert lines == ["  plant B  get_item_stock(code=KB-1)  1 ms"]
    events = [json.loads(line)["event"] for line in Path(tmp_path / Path(result.trace).name).read_text().splitlines()]
    assert events == ["start", "tools_list", "response", "tool_call", "response", "final_answer", "end"]
