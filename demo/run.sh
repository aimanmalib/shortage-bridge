#!/usr/bin/env bash
# One command for a judge: virtual env, seed both plant databases, start both apps, build both MCP servers with Synapse,
# ask Q1 and score it against the oracle. Stops the apps it started on exit (by port), also when a step fails.
# Usage: demo/run.sh [--no-build] [--keep]   (--keep leaves the apps running for demo/live_update.sh)
#        demo/run.sh --replay [TRACE|Q2|Q3|Q4]  (no key: replay a recorded run's tool calls, see eval/replay.py)
# Needs: Python 3.12, ANTHROPIC_API_KEY (environment or .env), and for the build step Synapse CLI on Node 20+.
# --replay needs Python 3.12 only (Q4 also uses git, to apply the live update's patch to a temporary copy).
# The whole live update without a key: demo/live_update.sh --replay.
set -euo pipefail
source "$(dirname "$0")/common.sh"
BUILD=1; KEEP=0; REPLAY=0; TRACE=()
for arg in "$@"; do
  case "$arg" in
    --no-build) BUILD=0 ;; --keep) KEEP=1 ;; --replay) REPLAY=1 ;;
    -*) echo "unknown option $arg" >&2; exit 2 ;;
    *) [ "$REPLAY" = 1 ] || { echo "a trace file or a question id goes after --replay" >&2; exit 2; }; TRACE=("$arg") ;;
  esac
done
ensure_venv
if [ "$REPLAY" = 1 ]; then
  # Fresh databases, both apps and both generated servers in a temporary copy; the model is not asked.
  # (The ${x[@]+...} form keeps an empty list from tripping `set -u` on bash 3.2, the macOS default.)
  exec "$PY" -m eval.replay ${TRACE[@]+"${TRACE[@]}"}
fi
"$PY" -c 'from agent.config import load_api_key; import sys; sys.exit(0 if load_api_key() else 1)' \
  || { echo "ANTHROPIC_API_KEY is not set: export it or copy .env.example to .env" >&2; exit 2; }
trap '[ "$KEEP" = 1 ] || stop_started_apps' EXIT
bash scripts/seed.sh
if [ "$BUILD" = 1 ]; then need_synapse; bash scripts/build_servers.sh; else echo "skipping the Synapse build; using the committed servers"; fi
start_apps
ask_and_score Q1
