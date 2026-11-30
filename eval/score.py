"""Score one agent run against the oracle (PRD §3.1-3.2, §6 K6).

- Correct = every field the oracle states is equal: lists compared as sets, `excluded` by lot id, `eta` as an instant
  (± 0 minutes), integers exactly.
- Provenance = share of value atoms in the answer (codes, quantities, lot ids, bins, eta, excluded lots, work orders) that
  are traced to the output of a tool call the answer cites for that field. Traced means the value appears in the cited
  output, or is one of the documented derivations: EA = box quantity x the free boxes of the answer's lots (lot boxes less
  their reservations), or ETA = a cited shipping cutoff + a cited lane transit time. An atom with no citation is untraced.
- A run passes only when it is correct and provenance is 100 %.
- Usage: python -m eval.score runs/ask-Q1-*.jsonl [--question Q1] [--brief]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

SET_FIELDS = ("lots", "bins", "covered_work_orders")
BOX_FACTOR_KEYS = ("boxQty", "box_qty", "ea_per_external")
TRANSIT_KEYS = ("transit_minutes", "transitMinutes")
CUTOFF_KEYS = ("cutoffLocal", "cutoff_local")
_DECODER = json.JSONDecoder()


def load_trace(path: Path) -> dict:
    """The final answer and every tool output of one `runs/*.jsonl` trace."""
    events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    start = next((e for e in events if e.get("event") == "start"), {})
    answers = [e["answer"] for e in events if e.get("event") == "final_answer"]
    end = next((e for e in events if e.get("event") == "end"), {})
    outputs = {e["id"]: e.get("output", "") for e in events if e.get("event") == "tool_call"}
    return {"question_id": start.get("question_id"), "answer": answers[-1] if answers and end.get("ok") else None,
            "outputs": outputs, "end": end}


def _json_values(text: str) -> list:
    """Every JSON document in a tool output (list tools print one object per item); text that is not JSON is skipped."""
    values, index = [], 0
    while index < len(text):
        brace = min((i for i in (text.find("{", index), text.find("[", index)) if i >= 0), default=-1)
        if brace < 0:
            break
        try:
            value, index = _DECODER.raw_decode(text, brace)
            values.append(value)
        except json.JSONDecodeError:
            index = brace + 1
    return values


def _walk(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)


def _objects(texts: list[str]) -> list[dict]:
    return [obj for text in texts for doc in _json_values(text) for obj in _walk(doc)]


def _numbers(texts: list[str]) -> set[int]:
    return {int(n) for text in texts for n in re.findall(r"(?<![\w.-])-?\d+(?![\w.])", text)}


def _pick(obj: dict, keys: tuple[str, ...]):
    return next((obj[k] for k in keys if k in obj), None)


def _ea_derived(value: int, answer: dict, objects: list[dict]) -> bool:
    """EA = box quantity x (boxes of the answer's lots - reservations on those lots), all from cited outputs."""
    lots = set(answer.get("lots") or [])
    if not lots:
        return False
    boxes = {o.get("lotNo") or o.get("lot_no"): o.get("qtyBoxes", o.get("qty_boxes")) for o in objects
             if (o.get("lotNo") or o.get("lot_no")) in lots and "rev" in o}
    reserved: dict[str, int] = {}
    for o in objects:
        lot = o.get("lotNo") or o.get("lot_no")
        if lot in lots and ("resNo" in o or "res_no" in o):
            reserved[lot] = reserved.get(lot, 0) + int(o.get("qtyBoxes", o.get("qty_boxes", 0)))
    if set(boxes) != lots or any(not isinstance(b, int) for b in boxes.values()):
        return False
    free = sum(boxes[lot] - reserved.get(lot, 0) for lot in lots)
    factors = {_pick(o, BOX_FACTOR_KEYS) for o in objects} - {None}
    return any(isinstance(f, int) and f * free == value for f in factors)


def _eta_derived(value: str, objects: list[dict]) -> bool:
    """ETA = a cited cutoff (local time + offset) + a cited transit time."""
    try:
        eta = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return False
    transits = {_pick(o, TRANSIT_KEYS) for o in objects} - {None}
    for o in objects:
        cutoff, offset = _pick(o, CUTOFF_KEYS), o.get("utcOffset", o.get("utc_offset"))
        if not (isinstance(cutoff, str) and isinstance(offset, str)):
            continue
        for minutes in transits:
            departed = eta - timedelta(minutes=int(minutes))
            local = departed.astimezone(datetime.fromisoformat(f"2000-01-01T00:00:00{offset}").tzinfo)
            if local.strftime("%H:%M") == cutoff:
                return True
    return False


def atoms(answer: dict) -> list[tuple[str, str, object]]:
    """(path, field, value) for every value in the answer that provenance must trace."""
    out = []
    for name in ("plant_b_code", "usable_qty_ea", "eta"):
        if answer.get(name) not in (None, ""):
            out.append((name, name, answer[name]))
    for name in SET_FIELDS:
        out += [(f"{name}[{i}]", name, v) for i, v in enumerate(answer.get(name) or [])]
    out += [(f"excluded[{i}]", "excluded", item.get("lot")) for i, item in enumerate(answer.get("excluded") or [])]
    return out


def _cited(answer: dict, path: str, field: str) -> list[str]:
    ids = []
    for item in answer.get("evidence") or []:
        cited = str(item.get("field", "")).strip()
        if cited == field or cited == path or cited.startswith(path + "."):
            ids.append(item.get("tool_call_id"))
    return ids


def provenance(answer: dict, outputs: dict[str, str]) -> dict:
    traced, untraced = 0, []
    all_atoms = atoms(answer)
    for path, field, value in all_atoms:
        texts = [outputs[i] for i in _cited(answer, path, field) if i in outputs]
        ok = False
        if texts:
            if isinstance(value, int) and not isinstance(value, bool):
                ok = value in _numbers(texts) or _ea_derived(value, answer, _objects(texts))
            elif field == "eta":
                ok = str(value) in "".join(texts) or _eta_derived(str(value), _objects(texts))
            else:
                ok = str(value) in "".join(texts)
        traced += ok
        if not ok:
            untraced.append(path)
    total = len(all_atoms)
    return {"atoms": total, "traced": traced, "pct": 100.0 if total == 0 else round(100.0 * traced / total, 2),
            "untraced": untraced}


def _same(field: str, got, want) -> bool:
    if field in SET_FIELDS:
        return isinstance(got, list) and set(got) == set(want)
    if field == "excluded":
        return isinstance(got, list) and {i.get("lot") for i in got} == {i["lot"] for i in want}
    if field == "eta" and got is not None and want is not None:
        try:
            return datetime.fromisoformat(got) == datetime.fromisoformat(want)
        except (TypeError, ValueError):
            return False
    return got == want


def score(answer: dict | None, expected: dict, outputs: dict[str, str]) -> dict:
    if answer is None:
        return {"correct": False, "fields": {}, "provenance": None, "passed": False, "error": "no final answer"}
    fields = {name: _same(name, answer.get(name), want) for name, want in expected.items()}
    prov = provenance(answer, outputs)
    correct = all(fields.values())
    return {"correct": correct, "fields": fields, "provenance": prov, "passed": correct and prov["pct"] == 100.0}


def brief_line(path: Path, result: dict) -> str:
    prov = result.get("provenance") or {}
    untraced = f" (untraced: {', '.join(prov['untraced'])})" if prov.get("untraced") else ""
    return (f"{path.name}: {'PASS' if result['passed'] else 'not passed'} | correct {result['correct']}"
            f" | provenance {prov.get('pct')}%{untraced}")


def main(argv: list[str]) -> int:
    from eval.oracle import expected as oracle_expected

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("traces", nargs="+", type=Path)
    parser.add_argument("--question", help="question id (default: the one recorded in the trace)")
    parser.add_argument("--brief", action="store_true", help="one human-readable line per trace")
    args = parser.parse_args(argv)
    failed = 0
    for path in args.traces:
        trace = load_trace(path)
        result = score(trace["answer"], oracle_expected(args.question or trace["question_id"]), trace["outputs"])
        failed += not result["passed"]
        print(brief_line(path, result) if args.brief else json.dumps({"trace": str(path), **result}))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
