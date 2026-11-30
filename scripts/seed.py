"""Build each plant database from its seed.sql (paths from config/ports.toml). Usage: seed.py [system_key ...] [--out DIR]."""
from __future__ import annotations

import argparse
import sqlite3
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def systems() -> dict[str, dict]:
    cfg = tomllib.loads((ROOT / "config" / "ports.toml").read_text(encoding="utf-8"))
    return {key: value for key, value in cfg.items() if "db" in value and "dir" in value}


def build(seed_sql: Path, target: Path) -> Path:
    """Write a fresh database to `target` (replaced atomically) from `seed_sql`."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.unlink(missing_ok=True)
    conn = sqlite3.connect(tmp)
    try:
        conn.executescript(seed_sql.read_text(encoding="utf-8"))
        conn.commit()
    finally:
        conn.close()
    tmp.replace(target)
    return target


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("keys", nargs="*", help="system keys from config/ports.toml (default: all)")
    parser.add_argument("--out", type=Path, help="write databases into this folder instead of the configured paths")
    args = parser.parse_args(argv)
    known = systems()
    unknown = [k for k in args.keys if k not in known]
    if unknown:
        print(f"unknown system: {', '.join(unknown)} (known: {', '.join(known)})", file=sys.stderr)
        return 2
    for key in args.keys or list(known):
        cfg = known[key]
        target = (args.out / Path(cfg["db"]).name) if args.out else ROOT / cfg["db"]
        build(ROOT / cfg["dir"] / "seed.sql", target)
        print(f"{key}: {target.relative_to(ROOT) if target.is_relative_to(ROOT) else target}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
