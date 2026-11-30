#!/usr/bin/env bash
# Undo demo/live_update.sh: stop the apps on their ports, reverse the quality-holds patch, rebuild the plant B server and
# check that it is back to its committed tools and that the plant sources match tests/baseline_sha256.txt.
set -euo pipefail
source "$(dirname "$0")/common.sh"
need_venv; need_synapse
PATCH=patches/plant-b-quality-holds.patch
SERVER=systems/plant-b-inventory/synapse_auto_server.py
"$PY" scripts/apps.py stop
if git apply -R --check "$PATCH" 2>/dev/null; then git apply -R "$PATCH"; echo "patch reversed"; else echo "patch was not applied"; fi
bash scripts/build_servers.sh plant_b_inventory --discover
# The rebuild rewrites the scan cache's timestamp; when the server itself is back to the committed one, keep the committed cache.
if git diff --quiet -- "$SERVER"; then
  git checkout -- systems/plant-b-inventory/.synapse/surface_cache.json
  echo "plant B server is identical to the committed one"
else
  echo "plant B server differs from the committed one:" >&2; git diff --stat -- "$SERVER" >&2; exit 1
fi
sha256sum -c --quiet tests/baseline_sha256.txt && echo "plant sources match the baseline"
"$PY" scripts/check_update.py snapshot
