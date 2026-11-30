"""Command line: `python -m agent ask Q1` (a question id from eval/questions.toml) or `python -m agent ask "free text"`.

The plant apps must be running (ports from config/ports.toml). Prints the final answer as JSON and a one-line summary;
the full trace goes to runs/. Exit code 0 only when a valid final answer came back.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tomllib
from pathlib import Path

from agent.config import ROOT, agent_settings, load_api_key, systems


def resolve_question(arg: str) -> tuple[str, str]:
    questions = tomllib.loads((ROOT / "eval" / "questions.toml").read_text(encoding="utf-8"))
    entry = questions.get(arg)
    if isinstance(entry, dict) and "text" in entry:
        return arg, entry["text"]
    return "adhoc", arg


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m agent", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    ask = sub.add_parser("ask", help="answer one question")
    ask.add_argument("question", help="question id (e.g. Q1) or the question text")
    ask.add_argument("--trace-dir", type=Path, default=ROOT / "runs")
    ask.add_argument("--quiet", action="store_true", help="do not print one line per tool call while the agent works")
    ask.add_argument("--systems", nargs="*", choices=sorted(systems()), help="servers to connect (default: all)")
    args = parser.parse_args(argv)

    key = load_api_key()
    if not key:
        print("ANTHROPIC_API_KEY is not set (environment or .env); see .env.example", file=sys.stderr)
        return 2
    import anthropic  # imported here so --help works without the SDK configured

    from agent.loop import run_question

    qid, text = resolve_question(args.question)
    client = anthropic.AsyncAnthropic(api_key=key)
    result = asyncio.run(run_question(qid, text, client, agent_settings(), trace_dir=args.trace_dir, keys=args.systems,
                                       progress=None if args.quiet else lambda line: print(line, file=sys.stderr, flush=True)))
    if result.answer is not None:
        print(json.dumps(result.answer, indent=2))
    usd = "unpriced" if result.usd is None else f"${result.usd:.4f}"
    print(f"{qid}: {'ok' if result.ok else 'FAILED'} | model {', '.join(result.models) or '-'} | {result.tool_calls} tool calls"
          f" | {result.usage.get('input_tokens', 0)} in / {result.usage.get('output_tokens', 0)} out tokens | {usd}"
          f" | {result.wall_s:.1f} s | trace {result.trace}", file=sys.stderr)
    for line in ([result.error] if result.error else []) + result.problems:
        print(f"  {line}", file=sys.stderr)
    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
