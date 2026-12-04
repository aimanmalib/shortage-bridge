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

# Create the virtual env on first use (the no-key replays need nothing else). Needs Python 3.12 or newer: an older
# python3 (macOS ships 3.9) is refused with one sentence before any .venv is created.
ensure_venv() {
  [ -x "$PY" ] && return 0
  local base="" cand ver major minor rest
  for cand in python3.12 python3; do
    if command -v "$cand" >/dev/null 2>&1; then base="$cand"; break; fi
  done
  ver=""
  [ -z "$base" ] || ver="$("$base" -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])' 2>/dev/null || true)"
  major="${ver%%.*}"; rest="${ver#*.}"; minor="${rest%%.*}"
  if ! [[ "$major" =~ ^[0-9]+$ && "$minor" =~ ^[0-9]+$ ]] || [ "$major" -lt 3 ] || { [ "$major" -eq 3 ] && [ "$minor" -lt 12 ]; }; then
    local found="${ver:+Python $ver}"
    found="${found:-no working python3}"
    echo "This demo needs Python 3.12 or newer and found $found; install Python 3.12 or newer (for example: brew install python@3.12) and run it again." >&2
    exit 2
  fi
  "$base" -m venv .venv
  "$PY" -m pip install --quiet -r requirements.txt
}

# Check files against a list of "<sha256>  <path>" lines (the form of tests/baseline_sha256.txt) with the venv Python,
# so the same check runs on Linux, macOS and WSL without a platform hash tool. Prints each file that differs or is missing.
check_sha256() {
  "$PY" - "$1" <<'CHECK'
import hashlib, re, sys
bad = 0
for line in open(sys.argv[1], encoding="utf-8"):
    if not line.strip():
        continue
    m = re.match(r"^([0-9a-fA-F]{64}) [ *](.+)$", line.rstrip("\n"))
    if not m:
        print(f"unreadable line: {line.rstrip()}", file=sys.stderr); bad += 1; continue
    want, path = m.group(1).lower(), m.group(2)
    try:
        got = hashlib.sha256(open(path, "rb").read()).hexdigest()
    except OSError:
        print(f"{path}: missing", file=sys.stderr); bad += 1; continue
    if got != want:
        print(f"{path}: differs from the baseline", file=sys.stderr); bad += 1
sys.exit(1 if bad else 0)
CHECK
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
