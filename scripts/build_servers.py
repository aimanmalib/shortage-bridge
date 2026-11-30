"""Generate one MCP server per plant system with Synapse CLI (PRD §4.3, K4, K10).

Reads the endpoint lists from config/endpoints.toml and the system folders from config/ports.toml, then runs, inside each
system folder:

    synapse -y build --local --auto --smart-names --endpoints "<exposed endpoints>"

Usage: build_servers.py [system_key ...] [--live-update] [--discover] [--dry-run]

--live-update adds the `live_update` endpoints of a system (used by the live-update demo); --discover asks Synapse to rescan
the code instead of reusing its last scan. Telemetry is always off. The Anthropic key comes from the environment or `.env`
and is never printed.
"""
from __future__ import annotations

import argparse
import os
import shlex
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config"


def load(name: str) -> dict:
    return tomllib.loads((CONFIG / name).read_text(encoding="utf-8"))


def systems() -> dict[str, dict]:
    """System key -> {dir, exposed, live_update}; only systems present in both config files."""
    ports, endpoints = load("ports.toml"), load("endpoints.toml")
    out = {}
    for key, ep in endpoints.items():
        if key in ports and "dir" in ports[key]:
            out[key] = {"dir": ROOT / ports[key]["dir"], "exposed": list(ep.get("exposed", [])),
                        "live_update": list(ep.get("live_update", []))}
    return out


def endpoint_list(system: dict, live_update: bool) -> list[str]:
    """Endpoints handed to Synapse. Never reads `not_exposed`: those routes cannot become tools."""
    return system["exposed"] + (system["live_update"] if live_update else [])


def command(endpoints: list[str], discover: bool) -> list[str]:
    cmd = ["synapse", "-y", "build", "--local", "--auto", "--smart-names", "--endpoints", ",".join(endpoints)]
    if discover:
        cmd.append("--discover")
    return cmd


def read_env_file(path: Path) -> dict[str, str]:
    """KEY=VALUE lines of a dotenv file (no shell expansion). Missing file = empty."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def build_env(base: dict[str, str], dotenv: dict[str, str]) -> dict[str, str]:
    """Environment for synapse: the process env wins over .env; telemetry is forced off."""
    env = dict(base)
    for key, value in dotenv.items():
        if value and not env.get(key):
            env[key] = value
    env["SYNAPSE_TELEMETRY"] = "0"
    return env


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("keys", nargs="*", help="system keys from config/endpoints.toml (default: all)")
    parser.add_argument("--live-update", action="store_true", help="also expose the live_update endpoints")
    parser.add_argument("--discover", action="store_true", help="rescan the code instead of reusing the last scan")
    parser.add_argument("--dry-run", action="store_true", help="print the commands only")
    args = parser.parse_args(argv)

    known = systems()
    unknown = [k for k in args.keys if k not in known]
    if unknown:
        print(f"unknown system(s): {', '.join(unknown)}; known: {', '.join(known)}", file=sys.stderr)
        return 2
    env = build_env(dict(os.environ), read_env_file(ROOT / ".env"))
    if not args.dry_run:
        if not shutil.which("synapse", path=env.get("PATH")):
            print("synapse not found: npm install -g @2ndbrainlabs-ai/synapse-cli (Node 20 or newer)", file=sys.stderr)
            return 2
        if not env.get("ANTHROPIC_API_KEY"):
            print("ANTHROPIC_API_KEY is not set (environment or .env)", file=sys.stderr)
            return 2
    for key in args.keys or list(known):
        system = known[key]
        cmd = command(endpoint_list(system, args.live_update), args.discover)
        print(f"[{key}] (cd {system['dir'].relative_to(ROOT)} && {shlex.join(cmd)})", flush=True)
        if args.dry_run:
            continue
        result = subprocess.run(cmd, cwd=system["dir"], env=env)
        if result.returncode != 0:
            print(f"[{key}] synapse build failed (exit {result.returncode})", file=sys.stderr)
            return result.returncode
        if not (system["dir"] / "synapse_auto_server.py").is_file():
            print(f"[{key}] synapse finished but wrote no synapse_auto_server.py", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
