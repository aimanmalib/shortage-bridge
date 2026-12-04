#!/usr/bin/env bash
# Live update (PRD §4.6, K8): a plant gains an endpoint while the agent and its client configuration stay unchanged.
# Usage: demo/live_update.sh [NAME]   NAME = a live update in config/endpoints.toml (default: the first, quality-holds;
#                                     `inbound` is the second example). Undo with demo/reset.sh.
#        demo/live_update.sh --replay [NAME]   no key, no Synapse: the recorded update replayed in a temporary copy
#                                     (the question before it, the patch and the server Synapse wrote for it, the same
#                                     question after it; every tool result compared with the recording, eval/replay.py)
#   1. apply the update's patch (and rebuild that plant's database when the patch brings new seed data)
#   2. restart the plant app
#   3. synapse build WITHOUT --discover: Synapse reuses its last scan, which predates the patch, so the new endpoint is
#      not found and the server keeps its tools
#   4. synapse build --discover: Synapse rescans the code and the endpoint becomes a tool
#   5. check: exactly one new tool per new endpoint, same server path, same client config hash
#   6. ask the update's question (scored by the oracle when it is one of the frozen questions)
# Starts the apps it needs and stops those on exit. Log: runs/live-update-<time>.log (default update) or
# runs/live-update-<name>-<time>.log.
set -euo pipefail
source "$(dirname "$0")/common.sh"
REPLAY=0; NAMES=()
for arg in "$@"; do
  case "$arg" in
    --replay) REPLAY=1 ;;
    -*) echo "unknown option $arg (usage: demo/live_update.sh [--replay] [NAME])" >&2; exit 2 ;;
    *) NAMES+=("$arg") ;;
  esac
done
[ "${#NAMES[@]}" -le 1 ] || { echo "usage: demo/live_update.sh [--replay] [NAME]" >&2; exit 2; }
if [ "$REPLAY" = 1 ]; then
  ensure_venv
  exec "$PY" -m eval.replay --live-update ${NAMES[@]+"${NAMES[@]}"}
fi
need_venv; need_synapse
SETTINGS="$("$PY" scripts/live_updates.py shell ${NAMES[@]+"${NAMES[@]}"})"
eval "$SETTINGS"
if [ "$DEFAULT" = 1 ]; then LOG="runs/live-update-$STAMP.log"; SUFFIX="-after"
else LOG="runs/live-update-$NAME-$STAMP.log"; SUFFIX="-after-$NAME"; fi
mkdir -p runs
already="$("$PY" scripts/live_updates.py applied | tr '\n' ' ')"
if [ -n "${already// }" ]; then
  echo "a live update is already applied (${already% }); run demo/reset.sh first" >&2; exit 1
fi
git apply --check "$PATCH" || { echo "$PATCH does not apply to this checkout" >&2; exit 1; }
exec > >(tee -a "$LOG") 2>&1
trap stop_started_apps EXIT
[ -f state/plant-a.sqlite ] && [ -f state/plant-b.sqlite ] || bash scripts/seed.sh
start_apps
banner "live update '$NAME': $PATCH on $SYSTEM"
if ! "$PY" scripts/live_updates.py cache-here "$SYSTEM"; then
  echo "== 0. Synapse's scan cache for $SYSTEM was written in another folder (it is keyed by the folder's path)."
  echo "      Building once as the code is now, so step 3 starts from a scan of this checkout."
  bash scripts/build_servers.sh "$SYSTEM"
fi
before="$("$PY" scripts/check_update.py snapshot)"
echo "== before: $before"
echo "== 1. apply $PATCH"; git apply "$PATCH"
echo "== 2. restart $SYSTEM"
"$PY" scripts/apps.py stop "$SYSTEM"
if [ "$RESEED" = 1 ]; then echo "   the patch brings new seed data: rebuilding the $SYSTEM database"; bash scripts/seed.sh "$SYSTEM"; fi
"$PY" scripts/apps.py start "$SYSTEM"
banner "3. synapse build WITHOUT --discover"
if bash scripts/build_servers.sh "$SYSTEM" --live-update "$NAME"; then
  echo "   (Synapse finished without an error)"
else
  echo "   (Synapse stopped with an error; the server file was not replaced)"
fi
if "$PY" scripts/check_update.py compare "$before"; then
  echo "== RESULT without --discover: no new tool. Synapse reused the scan from before the patch."
else
  echo "== RESULT without --discover: the tools changed anyway (Synapse rescanned this time)."
fi
banner "4. synapse build --discover"
bash scripts/build_servers.sh "$SYSTEM" --live-update "$NAME" --discover
"$PY" scripts/list_tools.py "$SYSTEM" --suffix="$SUFFIX"
banner "5. compare with the state before the patch"
"$PY" scripts/check_update.py compare "$before" "$NAME"
echo "== RESULT with --discover: one new tool per new endpoint; same server path; same client configuration."
banner "6. ask (same agent, same config)"
if [ "$SCORED" = 1 ]; then
  ask_and_score "$ASK"
else
  echo "Q: $ASK"
  "$PY" -m agent ask "$ASK"
  echo "trace: $(ls -t runs/ask-adhoc-*.jsonl | head -n 1)  (not scored: this question is not one of the frozen ones)"
fi
echo "log: $LOG"
