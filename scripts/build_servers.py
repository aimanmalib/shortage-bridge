"""Generate one MCP server per plant system with Synapse CLI (PRD §4.3, K4, K10).

Reads the endpoint lists from config/endpoints.toml and the system folders from config/ports.toml, then runs, inside each
system folder:

    synapse -y build --local --auto --smart-names --endpoints "<exposed endpoints>"

Usage: build_servers.py [system_key ...] [--live-update [NAME]] [--discover] [--all-endpoints] [--root DIR] [--dry-run]

--live-update adds the endpoints of one live update (`[<system>.live_update.<NAME>]`, default the first one listed; used by
the live-update demo) to the system it belongs to; --discover asks Synapse to rescan
the code instead of reusing its last scan. --all-endpoints passes Synapse's own --all-endpoints (every detected route becomes a
tool: the "all endpoints" ablation; only ever run inside a temporary copy given with --root).
Telemetry is always off. The Anthropic key comes from the environment or `.env` and is never printed.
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
SERVER_FILE = "synapse_auto_server.py"


def load(name: str) -> dict:
    return tomllib.loads((CONFIG / name).read_text(encoding="utf-8"))


def systems(root: Path = ROOT) -> dict[str, dict]:
    """System key -> {dir, exposed, live_update: {name: endpoints}}; only systems present in both config files. Folders
    resolve under `root`."""
    ports, endpoints = load("ports.toml"), load("endpoints.toml")
    out = {}
    for key, ep in endpoints.items():
        if key in ports and "dir" in ports[key]:
            out[key] = {"dir": Path(root) / ports[key]["dir"], "exposed": list(ep.get("exposed", [])),
                        "live_update": {name: list(u.get("endpoints", [])) for name, u in ep.get("live_update", {}).items()}}
    return out


def endpoint_list(system: dict, live_update: str | None) -> list[str]:
    """Endpoints handed to Synapse: the exposed ones plus those of the named live update when it belongs to this system.
    Never reads `not_exposed`: those routes cannot become tools."""
    return system["exposed"] + (system["live_update"].get(live_update, []) if live_update else [])


def command(endpoints: list[str] | None, discover: bool) -> list[str]:
    """`endpoints=None` = every detected route (Synapse --all-endpoints; ablation copies only)."""
    cmd = ["synapse", "-y", "build", "--local", "--auto", "--smart-names"]
    cmd += ["--all-endpoints"] if endpoints is None else ["--endpoints", ",".join(endpoints)]
    if discover:
        cmd.append("--discover")
    return cmd


def keep_server_path(folder: Path, before: set[str]) -> str | None:
    """Synapse 0.1.9 writes a rebuild next to the old server as synapse_auto_server_<n>.py. Move it over the original so
    the client keeps launching the same path (PRD K8). Returns the name that was moved, or None when nothing new appeared."""
    stem = SERVER_FILE.removesuffix(".py")
    new = sorted(p for p in folder.glob(f"{stem}_*.py") if p.name not in before and p.name.removeprefix(stem + "_")[:-3].isdigit())
    if not new:
        return None
    newest = max(new, key=lambda p: int(p.name.removeprefix(stem + "_")[:-3]))
    newest.replace(folder / SERVER_FILE)
    for extra in new:
        extra.unlink(missing_ok=True)
    return newest.name


def report(output: str, failed: bool, keep: int = 30) -> None:
    """Print Synapse's result lines (all of the tail when it failed), with local folders shortened so logs hold no host paths."""
    lines = [line.rstrip() for line in output.replace(str(ROOT), ".").replace(str(Path.home()), "~").splitlines()]
    picked = lines[-keep:] if failed else [line for line in lines if any(m in line for m in ("✓", "✗", "!", "Output", "rror"))]
    for line in picked:
        print(line, flush=True)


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
    parser.add_argument("--live-update", nargs="?", const="", default=None, metavar="NAME",
                        help="also expose the endpoints of this live update (no NAME = the first one in endpoints.toml)")
    parser.add_argument("--discover", action="store_true", help="rescan the code instead of reusing the last scan")
    parser.add_argument("--all-endpoints", action="store_true", help="every discovered route (ablation copies only)")
    parser.add_argument("--root", type=Path, default=ROOT, help="folder holding systems/ (default: the repo)")
    parser.add_argument("--dry-run", action="store_true", help="print the commands only")
    args = parser.parse_args(argv)

    known = systems(args.root.resolve())
    names = [n for v in known.values() for n in v["live_update"]]
    if args.live_update == "":
        args.live_update = names[0] if names else None
    if args.live_update is not None and args.live_update not in names:
        print(f"unknown live update {args.live_update!r}; known: {', '.join(names)}", file=sys.stderr)
        return 2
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
        cmd = command(None if args.all_endpoints else endpoint_list(system, args.live_update), args.discover)
        where = system["dir"].relative_to(ROOT) if system["dir"].is_relative_to(ROOT) else system["dir"]
        print(f"[{key}] (cd {where} && {shlex.join(cmd)})", flush=True)
        if args.dry_run:
            continue
        before = {p.name for p in system["dir"].glob("synapse_auto_server*.py")}
        result = subprocess.run(cmd, cwd=system["dir"], env=env, capture_output=True, text=True)
        report(result.stdout + result.stderr, failed=result.returncode != 0)
        if result.returncode != 0:
            print(f"[{key}] synapse build failed (exit {result.returncode})", file=sys.stderr)
            return result.returncode
        moved = keep_server_path(system["dir"], before)
        if moved:
            print(f"[{key}] {moved} -> {SERVER_FILE} (same path for the client)", flush=True)
        if not (system["dir"] / SERVER_FILE).is_file():
            print(f"[{key}] synapse finished but wrote no synapse_auto_server.py", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
