#!/usr/bin/env bash
# Live update (PRD §4.6, K8): plant B gains a quality-holds endpoint while the agent is unchanged.
#   1. apply patches/plant-b-quality-holds.patch   2. restart the plant B app   3. synapse build --discover for plant B
#   4. check: plant B has one tool more, same server path, same client config hash   5. ask Q4 and score it
# Starts the apps it needs and stops those on exit. Undo with demo/reset.sh. Log: runs/live-update-<time>.log
set -euo pipefail
source "$(dirname "$0")/common.sh"
need_venv; need_synapse
PATCH=patches/plant-b-quality-holds.patch
LOG="runs/live-update-$STAMP.log"
mkdir -p runs
exec > >(tee -a "$LOG") 2>&1
if ! git apply --check "$PATCH" 2>/dev/null; then
  echo "the patch does not apply (already applied?); run demo/reset.sh first" >&2; exit 1
fi
trap stop_started_apps EXIT
[ -f state/plant-a.sqlite ] && [ -f state/plant-b.sqlite ] || bash scripts/seed.sh
start_apps
before="$("$PY" scripts/check_update.py snapshot)"
echo "== before: $before"
echo "== 1. apply $PATCH"; git apply "$PATCH"
echo "== 2. restart plant B"; "$PY" scripts/apps.py stop plant_b_inventory; "$PY" scripts/apps.py start plant_b_inventory
echo "== 3. synapse build --discover (plant B)"; bash scripts/build_servers.sh plant_b_inventory --live-update --discover
"$PY" scripts/list_tools.py plant_b_inventory --suffix=-after
echo "== 4. compare"; "$PY" scripts/check_update.py compare "$before"
echo "== 5. ask Q4 (same agent, same config)"; ask_and_score Q4
echo "log: $LOG"
