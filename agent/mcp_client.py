"""MCP client: one stdio session per Synapse-generated server, opened fresh for every question (PRD §4.4, K8).

The toolbox lists tools on open, so a tool that a rebuilt server gained is used on the next question with no client change.
Tool names sent to the model carry the plant label (`A__get_part_details`) so the trace shows which system answered.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from contextlib import AsyncExitStack
from dataclasses import dataclass, field

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from agent.config import ROOT, systems

SERVER_FILE = "synapse_auto_server.py"
SEP = "__"


LOG_DIR = ROOT / "state" / "logs"

# A generated server puts a path argument into its URL as it is (`/parts/{part_no}`), and the HTTP library then resolves
# `..`: `part_no="../admin/audit-log"` answered with plant A's admin log, a route that is not a tool (measured,
# docs/02-DECISIONS.md D43). Path arguments are identifiers, so the client refuses anything else before the server sees it.
_TOOL_HEAD = re.compile(r'@mcp\.tool\(name="([^"]+)"')
_URL_LINE = re.compile(r'url = f"\{os\.environ\["ENDPOINT_BASE_URL"\]\}([^"]*)"')
_PLACEHOLDER = re.compile(r"\{(\w+)\}")
_PLAIN = re.compile(r"[A-Za-z0-9._~-]+")
REFUSED = "refused: a value that goes into the URL path must be a plain identifier (letters, digits, . _ ~ -)"


def path_arguments(server_text: str) -> dict[str, set[str]]:
    """Tool name -> the argument names a generated server writes into the URL path."""
    found: dict[str, set[str]] = {}
    current = None
    for line in server_text.splitlines():
        if match := _TOOL_HEAD.search(line):
            current = match.group(1)
        elif current and (match := _URL_LINE.search(line)):
            found[current] = set(_PLACEHOLDER.findall(match.group(1)))
            current = None
    return found


def unsafe_path_values(args: dict, names: set[str]) -> list[str]:
    """Names of path arguments whose value is not a plain identifier. A missing argument is left to the server."""
    bad = []
    for name in sorted(names):
        value = args.get(name)
        if value is None:
            continue
        plain = isinstance(value, (str, int)) and not isinstance(value, bool) and _PLAIN.fullmatch(str(value))
        if not plain or set(str(value)) <= {"."}:
            bad.append(name)
    return bad


def server_params(system: dict) -> StdioServerParameters:
    """How any client in this repo launches a generated server: same interpreter, base URL from config/ports.toml."""
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "SYSTEMROOT")}
    env["ENDPOINT_BASE_URL"] = f"http://{system['host']}:{system['port']}"
    return StdioServerParameters(command=sys.executable, args=[str(ROOT / system["dir"] / SERVER_FILE)], env=env)


def server_sha256(system: dict) -> str:
    return hashlib.sha256((ROOT / system["dir"] / SERVER_FILE).read_bytes()).hexdigest()


def result_text(result) -> str:
    """Text the model sees for one MCP tool result: the server's text content, else its structured content as JSON."""
    texts = [c.text for c in (result.content or []) if getattr(c, "type", "") == "text"]
    if texts:
        return "\n".join(texts)
    return json.dumps(result.structuredContent) if result.structuredContent is not None else ""


@dataclass
class ToolCall:
    """One executed tool call, as written to the trace."""
    id: str
    name: str
    system: str
    input: dict
    output: str
    is_error: bool
    ms: int


@dataclass
class Toolbox:
    """Tools from every server for one question. `listing` records each server's tools/list for the trace."""
    sessions: dict[str, ClientSession] = field(default_factory=dict)
    tools: list[dict] = field(default_factory=list)
    listing: list[dict] = field(default_factory=list)
    path_args: dict[str, set[str]] = field(default_factory=dict)  # prefixed tool name -> arguments that go into the URL

    def owner(self, name: str) -> tuple[str, str]:
        label, sep, tool = name.partition(SEP)
        if not sep or label not in self.sessions:
            raise KeyError(name)
        return label, tool

    async def call(self, call_id: str, name: str, args: dict) -> ToolCall:
        start = time.monotonic()
        try:
            label, tool = self.owner(name)
        except KeyError:
            return ToolCall(call_id, name, "?", args, f"unknown tool {name}", True, 0)
        bad = unsafe_path_values(args, self.path_args.get(name, set()))
        if bad:
            return ToolCall(call_id, name, label, args, f"argument {', '.join(bad)} {REFUSED}", True, 0)
        try:
            result = await self.sessions[label].call_tool(tool, args)
            text, is_error = result_text(result), bool(result.isError)
        except Exception as exc:  # a failing server must not end the run; the model sees the error
            text, is_error = f"{type(exc).__name__}: {exc}", True
        return ToolCall(call_id, name, label, args, text, is_error, int((time.monotonic() - start) * 1000))


def to_api_tool(label: str, tool) -> dict:
    schema = dict(tool.inputSchema or {"type": "object", "properties": {}})
    schema.setdefault("type", "object")
    return {"name": f"{label}{SEP}{tool.name}", "description": f"[plant {label}] {tool.description or ''}".strip(),
            "input_schema": schema}


async def open_toolbox(stack: AsyncExitStack, keys: list[str] | None = None, known: dict[str, dict] | None = None) -> Toolbox:
    """Start every server over stdio, initialise and list its tools. Sessions close when `stack` closes.

    `known` replaces config/ports.toml systems (the eval passes copies whose `dir` is an absolute temporary folder).
    """
    box = Toolbox()
    known = known or systems()
    for key in keys or list(known):
        system = known[key]
        # The generated servers log every request at INFO on stderr; keep that in state/logs, not in the terminal.
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        errlog = stack.enter_context(open(LOG_DIR / f"mcp-{key}.log", "a", encoding="utf-8"))
        read, write = await stack.enter_async_context(stdio_client(server_params(system), errlog=errlog))
        session = await stack.enter_async_context(ClientSession(read, write))
        await session.initialize()
        listed = (await session.list_tools()).tools
        box.sessions[system["label"]] = session
        box.tools.extend(to_api_tool(system["label"], t) for t in listed)
        server_text = (ROOT / system["dir"] / SERVER_FILE).read_text(encoding="utf-8")
        for tool, names in path_arguments(server_text).items():
            box.path_args[f"{system['label']}{SEP}{tool}"] = names
        box.listing.append({"system": key, "label": system["label"], "server": f"{system['dir']}/{SERVER_FILE}",
                            "server_sha256": server_sha256(system), "tools": sorted(t.name for t in listed)})
    return box
