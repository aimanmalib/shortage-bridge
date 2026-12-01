"""Before/after check for the live update (PRD K8).

Usage: check_update.py snapshot                   prints one JSON line: tools per plant, server paths, client config hash
       check_update.py compare '<json>' [NAME]    takes a new snapshot and checks it against an earlier one

compare passes when the system of live update NAME (config/endpoints.toml) gained exactly that update's endpoints as tools
(one tool per endpoint), every other system is unchanged, every server is launched from the same path and the agent's
client configuration hash is the same. Without NAME no system may gain or lose a tool.
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for extra in (ROOT, ROOT / "scripts"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from agent.config import client_config_sha256, systems  # noqa: E402
from agent.mcp_client import SERVER_FILE  # noqa: E402
from list_tools import list_tools  # noqa: E402
from live_updates import load as live_updates  # noqa: E402


def snapshot() -> dict:
    known = systems()
    return {"client_config_sha256": client_config_sha256(),
            "servers": {v["label"]: f"{v['dir']}/{SERVER_FILE}" for v in known.values()},
            "tools": {v["label"]: sorted(t["name"] for t in asyncio.run(list_tools(v))) for v in known.values()}}


def compare(before: dict, after: dict, added_per_label: dict[str, int]) -> list[str]:
    """Problems found; empty = the update was handled with no client change."""
    problems = []
    if before["client_config_sha256"] != after["client_config_sha256"]:
        problems.append("client configuration changed")
    if before["servers"] != after["servers"]:
        problems.append(f"server paths changed: {before['servers']} -> {after['servers']}")
    for label, tools in before["tools"].items():
        now = after["tools"].get(label, [])
        want = len(tools) + added_per_label.get(label, 0)
        if len(now) != want or not set(tools) <= set(now):
            problems.append(f"plant {label}: {len(tools)} -> {len(now)} tools, expected {want} keeping the old ones")
    return problems


def added_per_label(update: str | None) -> dict[str, int]:
    """Tools each plant must gain: the update's endpoint count for its system, 0 for every other one (and for no update)."""
    chosen = live_updates()[update] if update else None
    return {v["label"]: len(chosen["endpoints"]) if chosen and chosen["system"] == k else 0 for k, v in systems().items()}


def main(argv: list[str]) -> int:
    if argv[:1] == ["snapshot"]:
        print(json.dumps(snapshot()))
        return 0
    if argv[:1] == ["compare"] and len(argv) in (2, 3):
        before, after = json.loads(argv[1]), snapshot()
        for label in before["tools"]:
            new = sorted(set(after["tools"].get(label, [])) - set(before["tools"][label]))
            print(f"plant {label}: {len(before['tools'][label])} -> {len(after['tools'].get(label, []))} tools"
                  + (f" (new: {', '.join(new)})" if new else ""))
        print(f"server paths same: {before['servers'] == after['servers']}; client config hash same: "
              f"{before['client_config_sha256'] == after['client_config_sha256']}")
        problems = compare(before, after, added_per_label(argv[2] if len(argv) == 3 else None))
        for line in problems:
            print(f"PROBLEM: {line}", file=sys.stderr)
        return 1 if problems else 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
