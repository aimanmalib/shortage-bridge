#!/usr/bin/env bash
# Rebuild the plant databases in state/ from systems/*/seed.sql. Safe to run again: each file is replaced whole.
set -euo pipefail
cd "$(dirname "$0")/.."
PY=".venv/bin/python"; [ -x "$PY" ] || PY="python3"
exec "$PY" scripts/seed.py "$@"
