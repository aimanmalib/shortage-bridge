"""Start each Synapse-generated MCP server over stdio and record its tools/list (PRD §4.3, K8).

Usage: list_tools.py [system_key ...] [--out DIR] [--suffix TEXT]

Writes <out>/tools-<label>.json (label from config/ports.toml) with the server file's sha256 and every tool's name, description
and input schema. Listing tools does not call the plant APIs, so the apps need not be running.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import sys
from pathlib import Path

from mcp import ClientSession
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# One definition of how a server is launched, shared with the agent.
from agent.config import systems  # noqa: E402
from agent.mcp_client import SERVER_FILE, server_params  # noqa: E402


async def list_tools(system: dict) -> list[dict]:
    async with stdio_client(server_params(system)) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.list_tools()
    return [{"name": t.name, "description": t.description, "inputSchema": t.inputSchema} for t in result.tools]


def record(key: str, system: dict, tools: list[dict]) -> dict:
    server = ROOT / system["dir"] / SERVER_FILE
    return {"system": key, "label": system["label"], "server": f"{system['dir']}/{SERVER_FILE}",
            "server_sha256": hashlib.sha256(server.read_bytes()).hexdigest(), "tool_count": len(tools),
            "tools": sorted(tools, key=lambda t: t["name"])}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("keys", nargs="*", help="system keys from config/ports.toml (default: all)")
    parser.add_argument("--out", type=Path, default=ROOT / "runs", help="output folder (default runs/)")
    parser.add_argument("--suffix", default="", help="appended to the file name, e.g. -after for the live update")
    args = parser.parse_args(argv)
    known = systems()
    unknown = [k for k in args.keys if k not in known]
    if unknown:
        print(f"unknown system(s): {', '.join(unknown)}", file=sys.stderr)
        return 2
    args.out.mkdir(parents=True, exist_ok=True)
    for key in args.keys or list(known):
        data = record(key, known[key], asyncio.run(list_tools(known[key])))
        target = args.out / f"tools-{known[key]['label']}{args.suffix}.json"
        target.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        print(f"{target.relative_to(ROOT) if target.is_relative_to(ROOT) else target}: {data['tool_count']} tools "
              f"({', '.join(t['name'] for t in data['tools'])})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
