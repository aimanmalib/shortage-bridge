"""Start, stop and check the two plant apps on the ports in config/ports.toml (PRD §4.6).

Usage: apps.py start|stop|status [system_key ...] [--root DIR]

start  launches `python -m uvicorn app:app` in each system folder (under --root, default the repo) as its own process
       group, writes its log to state/logs/<label>.log and waits until the port answers. A port that is already taken
       is an error: nothing is started over somebody else's process.
stop   stops whatever listens on each configured port (found by port, never by process name) and waits until it is free.
status prints which ports are listening.

The database each app reads comes from the env variable named in config/ports.toml (PLANT_A_DB, PLANT_B_DB) when set.
"""
from __future__ import annotations

import argparse
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOG_DIR = ROOT / "state" / "logs"


def settings() -> dict:
    cfg = tomllib.loads((ROOT / "config" / "ports.toml").read_text(encoding="utf-8"))
    return cfg.get("apps", {})


def systems() -> dict[str, dict]:
    cfg = tomllib.loads((ROOT / "config" / "ports.toml").read_text(encoding="utf-8"))
    return {k: v for k, v in cfg.items() if isinstance(v, dict) and "dir" in v and "port" in v}


def listening(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((host, port)) == 0


def pids_on_port(port: int) -> list[int]:
    """PIDs listening on a TCP port: `ss` on Linux, `lsof` elsewhere. Empty when neither tool can tell."""
    if shutil.which("ss"):
        out = subprocess.run(["ss", "-ltnpH", f"sport = :{port}"], capture_output=True, text=True).stdout
        found = set()
        for part in out.split("pid=")[1:]:
            digits = part.split(",", 1)[0]
            if digits.isdigit():
                found.add(int(digits))
        return sorted(found)
    if shutil.which("lsof"):
        out = subprocess.run(["lsof", "-ti", f"tcp:{port}", "-sTCP:LISTEN"], capture_output=True, text=True).stdout
        return sorted({int(p) for p in out.split() if p.isdigit()})
    return []


def wait_for(host: str, port: int, up: bool, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if listening(host, port) == up:
            return True
        time.sleep(0.2)
    return listening(host, port) == up


SECRET_ENDINGS = ("_API_KEY", "_TOKEN", "_SECRET", "_PASSWORD")


def app_environment(extra: dict[str, str] | None = None) -> dict[str, str]:
    """What a plant app is started with: this process's environment without anything named like a credential (the apps
    never call a model, so they get no key), plus `extra`."""
    kept = {k: v for k, v in os.environ.items() if not k.upper().endswith(SECRET_ENDINGS)}
    return {**kept, **(extra or {})}


def start(keys: list[str] | None = None, root: Path = ROOT, env: dict[str, str] | None = None) -> dict[str, int]:
    """Start the apps; returns {key: pid}. Raises RuntimeError (after stopping what it started) on any failure."""
    known, cfg = systems(), settings()
    timeout = float(cfg.get("startup_timeout_s", 20))
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    started: dict[str, int] = {}
    try:
        for key in keys or list(known):
            system = known[key]
            host, port = system["host"], int(system["port"])
            if listening(host, port):
                raise RuntimeError(f"port {port} ({key}) is already in use; stop it first (scripts/apps.py stop)")
            log = (LOG_DIR / f"{system['label']}.log").open("ab")
            proc = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "app:app", "--host", host, "--port", str(port)],
                cwd=Path(root) / system["dir"], env=app_environment(env), stdout=log, stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL, start_new_session=True)
            log.close()
            started[key] = proc.pid
            if not wait_for(host, port, True, timeout) or proc.poll() is not None:
                raise RuntimeError(f"{key} did not start on port {port}; see {LOG_DIR / (system['label'] + '.log')}")
    except Exception:
        stop(list(started))
        raise
    return started


def stop(keys: list[str] | None = None) -> list[int]:
    """Stop whatever listens on each configured port. Returns the PIDs signalled."""
    known, cfg = systems(), settings()
    timeout = float(cfg.get("stop_timeout_s", 10))
    signalled = []
    for key in keys or list(known):
        system = known[key]
        host, port = system["host"], int(system["port"])
        for pid in pids_on_port(port):
            try:
                os.kill(pid, signal.SIGTERM)
                signalled.append(pid)
            except ProcessLookupError:
                pass
        if not wait_for(host, port, False, timeout):
            for pid in pids_on_port(port):
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            if not wait_for(host, port, False, timeout):
                raise RuntimeError(f"port {port} ({key}) is still in use after stop")
    return signalled


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["start", "stop", "status"])
    parser.add_argument("keys", nargs="*", help="system keys from config/ports.toml (default: all)")
    parser.add_argument("--root", type=Path, default=ROOT, help="folder holding systems/ (default: the repo)")
    args = parser.parse_args(argv)
    known = systems()
    unknown = [k for k in args.keys if k not in known]
    if unknown:
        print(f"unknown system(s): {', '.join(unknown)} (known: {', '.join(known)})", file=sys.stderr)
        return 2
    try:
        if args.action == "start":
            for key, pid in start(args.keys or None, args.root).items():
                print(f"{key}: started on port {known[key]['port']} (pid {pid})")
        elif args.action == "stop":
            pids = stop(args.keys or None)
            print(f"stopped {len(pids)} process(es)" if pids else "nothing was listening")
        else:
            for key in args.keys or list(known):
                state = "up" if listening(known[key]["host"], int(known[key]["port"])) else "down"
                print(f"{key}: port {known[key]['port']} {state}")
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
