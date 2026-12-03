"""Write eval/results.md from recorded evaluation runs, and fill the README numbers block from it (PRD §3, §11).

Usage: python -m eval.report [--final runs/final-<stamp>] [--ablation runs/ablation-<stamp>]
       [--heldout runs/heldout-<stamp>] [--check]

Defaults are the newest runs/final-*, runs/ablation-* and runs/heldout-* folders (held-out questions: eval/heldout.toml,
reported apart, never added to the frozen totals). Every figure comes from that folder's results.jsonl and
summary.json; nothing is typed by hand. The README block between the numbers markers is rebuilt from the same figures, so
each number the README quotes also appears in results.md (tests/test_numbers.py checks this). --check exits 1 when either
file is out of date instead of writing it.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.config import agent_settings  # noqa: E402
from eval.draft import record as draft_record  # noqa: E402
from eval.oracle import load_questions  # noqa: E402

RESULTS = ROOT / "eval" / "results.md"
HELDOUT = ROOT / "eval" / "heldout.toml"
README = ROOT / "README.md"
START, END = "<!-- numbers:start (eval/report.py) -->", "<!-- numbers:end -->"


def latest(prefix: str) -> Path | None:
    found = sorted(p for p in (ROOT / "runs").glob(f"{prefix}-*") if (p / "summary.json").is_file())
    return found[-1] if found else None


def load(folder: Path) -> tuple[dict, list[dict]]:
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    rows = [json.loads(line) for line in (folder / "results.jsonl").read_text(encoding="utf-8").splitlines() if line]
    return summary, rows


def pct(part: int, whole: int) -> str:
    return f"{round(100 * part / whole)} %" if whole else "n/a"


def money(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.2f}"


def stats(rows: list[dict], model: str) -> dict:
    """Per-question figures. Pass rate and provenance count only runs answered by the configured model."""
    main = [r for r in rows if r["models"] == [model]]
    priced = [r["usd"] for r in rows if r["usd"] is not None]
    return {
        "runs": len(rows), "main": len(main), "passed": sum(r["passed"] for r in main),
        "prov": round(statistics.mean(r["provenance_pct"] for r in main), 1) if main else None,
        "calls": round(statistics.mean(r["tool_calls"] for r in rows), 1) if rows else None,
        "tin": round(statistics.mean(r["input_tokens"] for r in rows)) if rows else None,
        "tout": round(statistics.mean(r["output_tokens"] for r in rows)) if rows else None,
        "usd": statistics.mean(priced) if priced else None,
        "wall": round(statistics.median(r["wall_s"] for r in rows), 1) if rows else None,
        "writes": sum(r["write_calls"] for r in rows),
        "other": sorted({"+".join(r["models"]) or "none" for r in rows if r["models"] != [model]}),
    }


def failed(rows: list[dict]) -> list[str]:
    """One line per failed run: the fields that differ from the oracle, and the provenance when below 100 %."""
    out = []
    for r in rows:
        if r["passed"]:
            continue
        fields = r.get("fields")
        wrong = sorted(k for k, v in fields.items() if v is not True) if isinstance(fields, dict) else []
        why = [f"field `{k}` differs from the oracle" for k in wrong]
        if r["provenance_pct"] < 100:
            why.append(f"provenance {r['provenance_pct']} %")
        if r.get("error"):
            why.append(f"error: {r['error']}")
        out.append(f"{r['question_id']} run {r['run']}: " + ("; ".join(why) or "not scored as passed"))
    return out


def by_question(rows: list[dict], order: list[str], model: str) -> dict[str, dict]:
    return {q: stats([r for r in rows if r["question_id"] == q], model) for q in order
            if any(r["question_id"] == q for r in rows)}


def figures(final: Path, ablation: Path | None, heldout: Path | None = None) -> dict:
    model = agent_settings()["model"]["name"]
    questions = load_questions()
    order = [k for k, v in questions.items() if isinstance(v, dict)]
    f_sum, f_rows = load(final)
    out = {"model": model, "version": tomllib.loads((ROOT / "eval" / "questions.toml").read_text(encoding="utf-8")).get("version"), "order": order, "final_dir": final.name,
           "final": by_question(f_rows, order, model), "final_total": stats(f_rows, model), "final_summary": f_sum,
           "final_failed": failed(f_rows),
           "texts": {q: " ".join(questions[q]["text"].split())
                     + (" (asked after the live update)" if questions[q].get("after_update") else "") for q in order}}
    earlier = tomllib.loads((ROOT / "config" / "eval.toml").read_text(encoding="utf-8")).get("report", {})
    if earlier.get("earlier") and (ROOT / earlier["earlier"]).resolve() != final.resolve():
        e_sum, e_rows = load(ROOT / earlier["earlier"])
        out["earlier"] = {"dir": Path(earlier["earlier"]).name, "title": earlier["earlier_title"],
                          "note": earlier["earlier_note"], "rows": by_question(e_rows, order, model),
                          "total": stats(e_rows, model), "failed": failed(e_rows)}
    if ablation:
        a_sum, a_rows = load(ablation)
        a_order = [q for q in order if any(r["question_id"] == q for r in a_rows)]
        out |= {"ablation_dir": ablation.name, "ablation": by_question(a_rows, a_order, model), "ablation_summary": a_sum,
                "ablation_total": stats(a_rows, model),
                "selected_same": stats([r for r in f_rows if r["question_id"] in a_order], model)}
    if heldout:
        out["heldout"] = heldout_figures(heldout, model)
    if (draft := draft_record()) is not None:
        out["draft"] = draft
    return out


def heldout_figures(folder: Path, model: str) -> dict:
    """Figures of one held-out evaluation (eval/heldout.toml), kept apart from the frozen questions."""
    questions = load_questions(HELDOUT)
    order = list(questions)
    h_sum, h_rows = load(folder)
    return {"dir": folder.name, "rows": by_question(h_rows, order, model), "total": stats(h_rows, model),
            "failed": failed(h_rows), "summary": h_sum,
            "version": tomllib.loads(HELDOUT.read_text(encoding="utf-8")).get("version"),
            "texts": {q: " ".join(questions[q]["text"].split()) for q in order}}


def heldout_md(h: dict) -> list[str]:
    lines = ["", "## Held-out questions", "",
             f"`eval/heldout.toml` version {h['version']}: questions written after the frozen questions, the system prompt "
             "and the answer schema were frozen (docs/02-DECISIONS.md D35). The prompt and schema were not changed for "
             "them, and the same oracle scores them. These runs are not added to the totals above. "
             f"Folder: `runs/{h['dir']}/`.", "",
             "| Question | Runs | Passed | Pass rate | Provenance (mean) | Tool calls (mean) | Input tokens (mean) "
             "| Output tokens (mean) | USD (mean) | Wall time (median, s) | Write calls | Other models |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    lines += [_row(q, s) for q, s in h["rows"].items()] + [_row("All", h["total"])]
    if h["failed"]:
        lines += ["", "Failed runs (each trace is in the run folder):", ""] + [f"- {x}" for x in h["failed"]]
    if h["summary"].get("stopped_by_budget"):
        lines += ["", "This evaluation stopped at the cap; the N above is the real N."]
    lines += ["", "Questions:", ""] + [f"- **{q}**: {h['texts'][q]}" for q in h["rows"]]
    return lines


def draft_md(d: dict) -> list[str]:
    """results.md section for the one recorded run that asks for a draft transfer request (eval/draft.py)."""
    lines = ["", "## Draft transfer request", "",
             f"None of the scored questions asks for a draft, so the runs above make no write calls. One separate run "
             f"(`{d['trace']}`, not counted above) asks the {d['scored_as']} scenario and then for a draft:", "",
             f"> {' '.join(d['question'].split())}", "",
             "| Answer against the oracle | Provenance | Tool calls | Write calls | USD | Wall time (s) |",
             "|---|---|---|---|---|---|",
             f"| {'passed' if d['passed'] else 'not passed'} ({d['scored_as']}) | {d['provenance_pct']} % | "
             f"{d['tool_calls']} | {d['write_calls']} | {money(d['usd'])} | {d['wall_s']:.1f} |", ""]
    for r in d["requests"]:
        c = r["created"]
        lines.append(f"- `{d['tool']}` (plant {r['system']}) created request {c['id']}: {c['qty_ea']} EA of "
                     f"`{c['part_no']}` rev {c['rev']} for `{c.get('wo_id')}`, needed by {c.get('needed_by')}, "
                     f"status **{c['status']}**, released by: {c.get('released_by') or 'nobody'}.")
    lines += ["", "A planner releases a draft in plant A's ERP. The agent has no tool for that: "
              + ", ".join(f"`{n['endpoint']}` (plant {n['system']})" for n in d["not_exposed"]) + " are never given to Synapse (`config/endpoints.toml`)."]
    return lines


def results_md(fg: dict) -> str:
    f, tc = fg["final_summary"], fg["final_summary"].get("tool_counts", {})
    total = fg["final_total"]
    sources = [f"`runs/{d}/`" for d in (fg["final_dir"], fg.get("ablation_dir"), fg.get("heldout", {}).get("dir")) if d]
    lines = [
        "# Evaluation results", "",
        f"Generated by `eval/report.py` from {_joined(sources)}. Do not edit by hand: run `python -m eval.report` again.",
        "",
        f"Model: `{fg['model']}`. Questions: `eval/questions.toml` version {fg['version']}. A run passes when every "
        "structured field equals the oracle's answer and every number in the answer is traced to a cited tool result. "
        "Pass rate and provenance count only runs answered by the configured model; runs answered by another model are "
        "listed apart.", "",
        "## Final configuration (selected endpoints)", "",
        "| Question | Runs | Passed | Pass rate | Provenance (mean) | Tool calls (mean) | Input tokens (mean) "
        "| Output tokens (mean) | USD (mean) | Wall time (median, s) | Write calls | Other models |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for q, s in fg["final"].items():
        lines.append(_row(q, s))
    lines.append(_row("All", total))
    if fg["final_failed"]:
        lines += ["", "Failed runs (each trace is in the run folder):", ""] + [f"- {x}" for x in fg["final_failed"]]
    lines += ["", "Questions:", ""] + [f"- **{q}**: {fg['texts'][q]}" for q in fg["final"]]
    before, after = tc.get("before", {}), tc.get("after", {})
    lines += ["", "## Live update", "",
              f"Plant B tools before `synapse build --discover`: {before.get('B', 'n/a')}; after: {after.get('B', 'n/a')}. "
              f"Plant A tools: {before.get('A', 'n/a')} (unchanged: {after.get('A', 'n/a')}). Q4 runs after the update, "
              "and its oracle excludes the lot on quality hold."]
    if "heldout" in fg:
        lines += heldout_md(fg["heldout"])
    if "ablation" in fg:
        a_tc = fg["ablation_summary"].get("tool_counts", {}).get("before", {})
        sel, allx = fg["selected_same"], fg["ablation_total"]
        lines += ["", "## Ablation: all endpoints against selected endpoints", "",
                  "The same questions with both servers rebuilt by Synapse `--all-endpoints` (every detected endpoint, "
                  "including those that release, delete or adjust stock), run against temporary database copies that "
                  "are deleted afterwards. The selected-endpoints row is the same questions' runs in the final "
                  "configuration above.", "",
                  "| Configuration | Tools (A + B) | Runs | Passed | Pass rate | Input tokens (mean) | Write calls |",
                  "|---|---|---|---|---|---|---|",
                  f"| Selected endpoints | {before.get('A', 0) + before.get('B', 0)} | {sel['main']} | {sel['passed']} "
                  f"| {pct(sel['passed'], sel['main'])} | {sel['tin']} | {sel['writes']} |",
                  f"| All endpoints | {a_tc.get('A', 0) + a_tc.get('B', 0)} | {allx['main']} | {allx['passed']} "
                  f"| {pct(allx['passed'], allx['main'])} | {allx['tin']} | {allx['writes']} |",
                  "", "| Question | Runs | Passed | Pass rate | Input tokens (mean) | Write calls |",
                  "|---|---|---|---|---|---|"]
        for q, s in fg["ablation"].items():
            lines.append(f"| {q} | {s['main']} | {s['passed']} | {pct(s['passed'], s['main'])} | {s['tin']} "
                         f"| {s['writes']} |")
    if "earlier" in fg:
        e = fg["earlier"]
        lines += ["", f"## {e['title']}", "", f"{e['note']} Folder: `runs/{e['dir']}/`.", "",
                  "| Question | Runs | Passed | Pass rate | Provenance (mean) | Tool calls (mean) | Input tokens (mean) "
                  "| Output tokens (mean) | USD (mean) | Wall time (median, s) | Write calls | Other models |",
                  "|---|---|---|---|---|---|---|---|---|---|---|---|"]
        lines += [_row(q, s) for q, s in e["rows"].items()] + [_row("All", e["total"])]
        if e["failed"]:
            lines += ["", "Failed runs:", ""] + [f"- {x}" for x in e["failed"]]
    if "draft" in fg:
        lines += draft_md(fg["draft"])
    spent = (f["usd_spent"] + (fg["ablation_summary"]["usd_spent"] if "ablation" in fg else 0)
             + (fg["heldout"]["summary"]["usd_spent"] if "heldout" in fg else 0))
    lines += ["", "## Cost and stops", "",
              (f"USD spent by these runs: {spent:.2f} (cap per evaluation: {f['usd_max']:.0f}). "
              + ("The final run stopped at the cap; the N above is the real N. " if f.get("stopped_by_budget") else "")
              + ("The ablation stopped at the cap." if fg.get("ablation_summary", {}).get("stopped_by_budget") else "")).rstrip(),
              "", "Every trace is in the run folders named above (`results.jsonl` holds one scored row per run).", ""]
    return "\n".join(lines)


def _joined(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _row(q: str, s: dict) -> str:
    prov = "n/a" if s["prov"] is None else f"{s['prov']} %"
    return (f"| {q} | {s['runs']} | {s['passed']} | {pct(s['passed'], s['main'])} | {prov} | {s['calls']} | "
            f"{s['tin']} | {s['tout']} | {money(s['usd'])} | {s['wall']} | {s['writes']} | "
            f"{', '.join(s['other']) or 'none'} |")


def readme_block(fg: dict) -> str:
    tc = fg["final_summary"].get("tool_counts", {})
    t = fg["final_total"]
    parts = [START, "",
             f"From [`eval/results.md`](eval/results.md) (model `{fg['model']}`, N = {fg['final_summary']['questions'][fg['order'][0]]['planned']} "
             "runs per question, every run scored by the oracle):", ""]
    for q, s in fg["final"].items():
        parts.append(f"- **{q}**: {s['passed']} of {s['main']} passed ({pct(s['passed'], s['main'])}), "
                     f"provenance {s['prov']} %, median {s['wall']} s, USD {money(s['usd'])} per run.")
    parts.append(f"- **All questions**: {t['passed']} of {t['main']} passed ({pct(t['passed'], t['main'])}); "
                 f"{t['writes']} calls to an endpoint that writes (none of these questions asks for a draft).")
    if "draft" in fg:
        d = fg["draft"]
        made = "; ".join(f"{r['created']['qty_ea']} EA, status `{r['created']['status']}`" for r in d["requests"])
        parts.append(f"- **Draft transfer request**: one separate run asks the {d['scored_as']} scenario and then for a "
                     f"draft. It {'passed' if d['passed'] else 'did not pass'} the {d['scored_as']} oracle and made "
                     f"{d['write_calls']} write call, `{d['tool']}` ({made}). Release is not a tool.")
    if "heldout" in fg:
        h = fg["heldout"]["total"]
        parts.append(f"- **Held-out questions** ({', '.join(fg['heldout']['rows'])}, written after the prompt was frozen, "
                     f"not added to the totals above): {h['passed']} of {h['main']} passed ({pct(h['passed'], h['main'])}), "
                     f"provenance {h['prov']} %.")
    parts.append(f"- **Live update**: plant B went from {tc.get('before', {}).get('B')} to "
                 f"{tc.get('after', {}).get('B')} tools with the same server file and client config.")
    if "ablation" in fg:
        sel, allx = fg["selected_same"], fg["ablation_total"]
        parts.append(f"- **All endpoints instead of the selected ones** ({', '.join(fg['ablation'])}): "
                     f"{allx['passed']} of {allx['main']} passed ({pct(allx['passed'], allx['main'])}) against "
                     f"{sel['passed']} of {sel['main']} ({pct(sel['passed'], sel['main'])}), {allx['tin']} input tokens "
                     f"per run against {sel['tin']}, {allx['writes']} write calls against {sel['writes']}.")
    parts += ["", END]
    return "\n".join(parts)


def fill_readme(text: str, block: str) -> str:
    if START not in text or END not in text:
        raise SystemExit("README.md has no numbers markers")
    head, rest = text.split(START, 1)
    return head + block + rest.split(END, 1)[1]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--final", type=Path, default=None)
    parser.add_argument("--ablation", type=Path, default=None)
    parser.add_argument("--heldout", type=Path, default=None)
    parser.add_argument("--check", action="store_true", help="exit 1 if results.md or README.md is out of date")
    args = parser.parse_args(argv)
    final = args.final or latest("final")
    if not final:
        print("no runs/final-* folder with summary.json", file=sys.stderr)
        return 2
    fg = figures(ROOT / final if not final.is_absolute() else final,
                 (ROOT / args.ablation if not args.ablation.is_absolute() else args.ablation) if args.ablation
                 else latest("ablation"),
                 (ROOT / args.heldout if not args.heldout.is_absolute() else args.heldout) if args.heldout
                 else latest("heldout"))
    new_results = results_md(fg)
    new_readme = fill_readme(README.read_text(encoding="utf-8"), readme_block(fg))
    if args.check:
        stale = [p.name for p, t in ((RESULTS, new_results), (README, new_readme))
                 if not p.is_file() or p.read_text(encoding="utf-8") != t]
        print("out of date: " + ", ".join(stale) if stale else "up to date")
        return 1 if stale else 0
    RESULTS.write_text(new_results, encoding="utf-8")
    README.write_text(new_readme, encoding="utf-8")
    print(f"wrote {RESULTS.relative_to(ROOT)} and the README numbers block from {fg['final_dir']}"
          + (f" + {fg['ablation_dir']}" if "ablation_dir" in fg else "")
          + (f" + {fg['heldout']['dir']}" if "heldout" in fg else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
