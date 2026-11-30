#!/usr/bin/env bash
# One command for a judge: virtual env, seed both plant databases, start both apps, build both MCP servers with Synapse,
# ask Q1 and score it against the oracle. Stops the apps it started on exit (by port), also when a step fails.
# Usage: demo/run.sh [--no-build] [--keep]   (--keep leaves the apps running for demo/live_update.sh)
# Needs: Python 3.12, ANTHROPIC_API_KEY (environment or .env), and for the build step Synapse CLI on Node 20+.
set -euo pipefail
source "$(dirname "$0")/common.sh"
BUILD=1; KEEP=0
for arg in "$@"; do
  case "$arg" in --no-build) BUILD=0 ;; --keep) KEEP=1 ;; *) echo "unknown option $arg" >&2; exit 2 ;; esac
done
if [ ! -x "$PY" ]; then
  python3.12 -m venv .venv 2>/dev/null || python3 -m venv .venv
  "$PY" -m pip install --quiet -r requirements.txt
fi
"$PY" -c 'from agent.config import load_api_key; import sys; sys.exit(0 if load_api_key() else 1)' \
  || { echo "ANTHROPIC_API_KEY is not set: export it or copy .env.example to .env" >&2; exit 2; }
trap '[ "$KEEP" = 1 ] || stop_started_apps' EXIT
bash scripts/seed.sh
if [ "$BUILD" = 1 ]; then need_synapse; bash scripts/build_servers.sh; else echo "skipping the Synapse build; using the committed servers"; fi
start_apps
ask_and_score Q1
