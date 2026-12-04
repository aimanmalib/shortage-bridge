#!/usr/bin/env bash
# The whole demo in one command, for a live session with judges: four acts with a clear heading each.
#   Act 1  reset           demo/reset.sh: no live update applied, servers identical to the committed ones
#   Act 2  Q1              both apps up, the agent asks the committed Synapse servers, the oracle scores the answer
#   Act 3  live update     demo/live_update.sh: patch plant B, synapse build without and with --discover, ask Q4
#   Act 4  reset           demo/reset.sh again, so the next run starts from the same place
# Without an API key the agent and Synapse cannot run: the script says so and replays the recorded runs instead
# (demo/live_update.sh --replay: Q1, the recorded update, Q4). Every check that can fail is made before act 1.
# Usage: demo/judge_day.sh [--dry-run]   (--dry-run: run the checks and print the plan; no app starts, nothing is asked)
# Exit codes: 0 done · 2 something to install or a key file to fix · 3 a plant port is taken · other = the failing step's.
# Log: runs/judge-day-<time>.log
set -euo pipefail
source "$(dirname "$0")/common.sh"
DRY=0
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY=1 ;;
    *) echo "unknown option $arg (usage: demo/judge_day.sh [--dry-run])" >&2; exit 2 ;;
  esac
done

# The recorded runs, for the no-key path and the fallback message (config/judge_day.toml viewer_url).
read_viewer='import tomllib,sys; print(tomllib.load(open(sys.argv[1],"rb"))["viewer_url"])'
VIEWER="$("$PY" -c "$read_viewer" config/judge_day.toml 2>/dev/null || python3 -c "$read_viewer" config/judge_day.toml 2>/dev/null \
  || echo "the recorded-run viewer (README)")"
problems=0; EXIT_CODE=0
say() { printf '  %s\n' "$*"; }
# problem CODE TEXT: the first problem's code is the exit code (2 install/key, 3 port).
problem() { printf '  To fix: %s\n' "$2"; problems=$((problems + 1)); [ "$EXIT_CODE" != 0 ] || EXIT_CODE="$1"; }

banner "Shortage Bridge: checks before the demo"
if [ -x "$PY" ]; then
  say "Python environment: found (.venv)"
else
  problem 2 "the Python environment is missing. Create it once with: python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt"
fi

MODE=live
if [ -x "$PY" ] && "$PY" -c 'from agent.config import load_api_key; import sys; sys.exit(0 if load_api_key() else 1)'; then
  say "API key: found (environment or .env; it is not printed)"
else
  MODE=replay
  say "API key: not found. The agent and Synapse need one, so this run replays the recorded runs instead (Q1, the live update, Q4)."
  say "  To run live: export ANTHROPIC_API_KEY=... (or put it in .env) and run this script again."
fi

if [ "$MODE" = live ]; then
  if command -v synapse >/dev/null 2>&1; then
    say "Synapse CLI: $(synapse --version 2>/dev/null | head -n 1 || echo found) on Node $(node --version 2>/dev/null || echo '?')"
  else
    problem 2 "Synapse CLI is not installed, and the live update needs it. Install it with: npm install -g @2ndbrainlabs-ai/synapse-cli (Node 20 or newer)"
  fi
fi

# Ports: the plant apps must not be running yet, and no other program may hold their ports.
while IFS=' ' read -r key _ port state; do
  [ -n "${key:-}" ] || continue
  if [ "$state" = up ]; then
    problem 3 "port $port (${key%:}) is already in use. If a plant app is still running from an earlier demo, stop it with: .venv/bin/python scripts/apps.py stop. If another program uses it, close that program or change the port in config/ports.toml."
  else
    say "port $port (${key%:}): free"
  fi
done < <([ -x "$PY" ] && "$PY" scripts/apps.py status || true)

applied=""
[ -x "$PY" ] && applied="$("$PY" scripts/live_updates.py applied | tr '\n' ' ')"
if [ -n "${applied// }" ]; then
  say "a live update is still applied (${applied% }); act 1 undoes it"
fi

if [ "$MODE" = live ]; then
  PLAN=("Act 1  reset: bash demo/reset.sh"
        "Act 2  Q1: bash demo/run.sh --no-build --keep (the committed Synapse servers; the oracle scores the answer)"
        "Act 3  live update: bash demo/live_update.sh (without, then with --discover; asks Q4)"
        "Act 4  reset: bash demo/reset.sh")
else
  PLAN=("Replay: bash demo/live_update.sh --replay (Q1, the recorded update, then Q4; every recorded tool call is sent again and compared; no key, Synapse is not run)"
        "One run only: bash demo/run.sh --replay (Q1), or with Q2, Q3, Q4 or a trace file after it"
        "The same runs in the viewer: ${VIEWER}#update")
fi
banner "Plan ($MODE)"
for step in "${PLAN[@]}"; do say "$step"; done

if [ "$problems" -gt 0 ]; then
  echo
  echo "Fix the $problems problem(s) above, then run demo/judge_day.sh again."
  [ "$DRY" = 1 ] && exit 0
  exit "$EXIT_CODE"
fi
if [ "$DRY" = 1 ]; then
  echo
  echo "Dry run: checks passed; nothing was started."
  exit 0
fi

mkdir -p runs
LOG="runs/judge-day-$STAMP.log"
exec > >(tee -a "$LOG") 2>&1

if [ "$MODE" = replay ]; then
  banner "Q1, the live update and Q4, replayed from the recorded runs (no API key)"
  rc=0; bash demo/live_update.sh --replay || rc=$?
  echo
  echo "Live, with a key, Synapse rebuilds plant B's server and the agent asks the model: export ANTHROPIC_API_KEY and run this script again."
  echo "The same recorded runs are in the viewer: ${VIEWER}#update"
  echo "log: $LOG"
  exit "$rc"
fi

# From here on the plant ports were free when we started, so whatever listens on them is ours.
finish() {
  local rc=$?
  "$PY" scripts/apps.py stop >/dev/null 2>&1 || true
  if [ "$rc" -ne 0 ]; then
    echo
    echo "The demo stopped (exit code $rc). The apps are stopped. Undo a half-applied update with: bash demo/reset.sh"
    echo "Fallback for the judges: the recorded runs at $VIEWER and the demo video."
  fi
  echo "log: $LOG"
}
trap finish EXIT

banner "Act 1 of 4: reset"
bash demo/reset.sh
banner "Act 2 of 4: Q1, both plants through their Synapse servers"
bash demo/run.sh --no-build --keep
banner "Act 3 of 4: live update (plant B gains an endpoint)"
bash demo/live_update.sh
banner "Act 4 of 4: reset"
bash demo/reset.sh
echo
echo "Done: Q1 answered, plant B updated and Q4 answered, everything back as it was."
