# Shared by demo/*.sh. Sourced, not run. Finds the repo, the venv Python and Synapse; starts/stops the plant apps by port.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export SYNAPSE_TELEMETRY=0
PY="$ROOT/.venv/bin/python"
# Synapse CLI needs Node 20+; use an nvm Node when the default one is older.
if ! command -v synapse >/dev/null 2>&1 || ! node -e 'process.exit(+process.versions.node.split(".")[0] < 20)' 2>/dev/null; then
  for dir in "$HOME"/.nvm/versions/node/v2[2-9]*/bin; do
    [ -x "$dir/synapse" ] && export PATH="$dir:$PATH" && break
  done
fi
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
STARTED_APPS=""

# Create the virtual env on first use (the no-key replays need nothing else).
ensure_venv() {
  [ -x "$PY" ] && return 0
  python3.12 -m venv .venv 2>/dev/null || python3 -m venv .venv
  "$PY" -m pip install --quiet -r requirements.txt
}

need_venv() {
  [ -x "$PY" ] || { echo "no .venv: python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt" >&2; exit 2; }
}

need_synapse() {
  command -v synapse >/dev/null 2>&1 || { echo "synapse not found: npm install -g @2ndbrainlabs-ai/synapse-cli (Node 20+)" >&2; exit 2; }
}

# Start the apps that are not already up; remember which ones, so stop_started_apps stops only those.
start_apps() {
  local key
  for key in plant_a_erp plant_b_inventory; do
    if "$PY" scripts/apps.py status "$key" | grep ' up$' >/dev/null; then
      echo "$key already running; leaving it as it is"
    else
      "$PY" scripts/apps.py start "$key"
      STARTED_APPS="$STARTED_APPS $key"
    fi
  done
}

stop_started_apps() {
  [ -z "$STARTED_APPS" ] || "$PY" scripts/apps.py stop $STARTED_APPS || true
  STARTED_APPS=""
}

# Ask a question, then score the trace against the oracle. Prints the trace path on the last line.
ask_and_score() {
  local qid="$1" trace
  "$PY" -m agent ask "$qid"
  trace="$(ls -t runs/ask-"$qid"-*.jsonl | head -n 1)"
  "$PY" -m eval.score --brief "$trace" || true
  echo "trace: $trace"
}

# A heading a judge can find in the scrolling output and in the log.
banner() {
  printf '\n==== %s ====\n' "$*"
}
