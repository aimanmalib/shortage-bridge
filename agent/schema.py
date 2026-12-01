"""The `final_answer` client tool (PRD §8): a strict schema, so the structured fields can be scored against the oracle."""
from __future__ import annotations

NARRATIVE_MAX_WORDS = 120
# Structured fields that must be backed by at least one evidence entry whenever they hold a value.
CITED_WHEN_SET = ("plant_b_code", "usable_qty_ea", "lots", "bins", "eta")

# Prompt v2 (D22): two of ten Q4 runs listed a partly reserved lot that was in use under `excluded`.
EXCLUDED_NOTE = ("Lots seen but not usable, each with the reason. List only whole lots that contribute nothing. A lot you are "
                 "using is never listed here, even if some of its boxes are reserved; say that in the narrative.")


def _nullable(kind: str, description: str) -> dict:
    return {"anyOf": [{"type": kind}, {"type": "null"}], "description": description}


def _strings(description: str) -> dict:
    return {"type": "array", "items": {"type": "string"}, "description": description}


def _object(properties: dict, description: str = "") -> dict:
    out = {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}
    if description:
        out["description"] = description
    return out


FIELDS = {
    "plant_b_code": _nullable("string", "Plant B item code that covers the need (e.g. as listed by plant B), or null if none."),
    "usable_qty_ea": _nullable("integer", "Quantity plant B can actually supply, in plant A units (EA), after reservations, "
                                          "revision rules and any excluded lots; null if it cannot be determined."),
    "lots": _strings("Plant B lot ids the usable quantity comes from."),
    "bins": _strings("Plant B rack-bins of those lots."),
    "eta": _nullable("string", "Arrival time at plant A as ISO 8601 with UTC offset, or null if none."),
    "excluded": {"type": "array", "description": EXCLUDED_NOTE,
                 "items": _object({"lot": {"type": "string"}, "reason": {"type": "string"}})},
    "covered_work_orders": _strings("Plant A work order ids that the usable quantity covers in full."),
    "evidence": {"type": "array", "description": "For every number, id, time or code in this answer: the answer field "
                                                 "(e.g. usable_qty_ea, eta, lots[0]) and the id of the tool call whose "
                                                 "result it comes from.",
                 "items": _object({"field": {"type": "string"}, "tool_call_id": {"type": "string"}})},
    "narrative": {"type": "string", "description": f"Plain-language answer for a planner, at most {NARRATIVE_MAX_WORDS} words."},
}

FINAL_ANSWER_TOOL_DESCRIPTION = ("Submit the final answer. Call this exactly once, after the data tools, and only with values "
                                 "taken from tool results (or computed from them, e.g. boxes x box quantity).")


def final_answer_tool(name: str, strict: bool) -> dict:
    tool = {"name": name, "description": FINAL_ANSWER_TOOL_DESCRIPTION, "input_schema": _object(FIELDS)}
    if strict:
        tool["strict"] = True
    return tool


def answer_problems(answer: dict, call_ids: set[str]) -> list[str]:
    """Checks the API cannot enforce: narrative length and evidence pointing at calls that really happened."""
    problems = []
    words = len(str(answer.get("narrative", "")).split())
    if words > NARRATIVE_MAX_WORDS:
        problems.append(f"narrative has {words} words (max {NARRATIVE_MAX_WORDS})")
    cited = {str(item.get("field", "")).split("[")[0] for item in answer.get("evidence", [])}
    for name in CITED_WHEN_SET:
        value = answer.get(name)
        if value not in (None, [], "") and name not in cited:
            problems.append(f"{name} has a value but no evidence entry")
    for item in answer.get("evidence", []):
        if item.get("tool_call_id") not in call_ids:
            problems.append(f"evidence for {item.get('field')} cites unknown tool call {item.get('tool_call_id')}")
    return problems
