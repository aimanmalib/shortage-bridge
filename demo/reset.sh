#!/usr/bin/env bash
# Undo demo/live_update.sh, whichever update it applied: stop the apps on their ports, reverse every applied live-update
# patch (config/endpoints.toml), rebuild the database of a plant whose patch brought seed data, rebuild the server of every
# plant that was patched or whose server differs from the committed one, then check that each server is identical to the
# committed one and that the plant sources match tests/baseline_sha256.txt. Log: runs/reset-<time>.log
set -euo pipefail
source "$(dirname "$0")/common.sh"
need_venv; need_synapse
mkdir -p runs
exec > >(tee -a "runs/reset-$STAMP.log") 2>&1
"$PY" scripts/apps.py stop
touched=""; reseed=""
for name in $("$PY" scripts/live_updates.py applied); do
  eval "$("$PY" scripts/live_updates.py shell "$name")"
  git apply -R "$PATCH"; echo "reversed $PATCH"
  touched="$touched $SYSTEM"
  if [ "$RESEED" = 1 ]; then reseed="$reseed $SYSTEM"; fi
done
[ -n "$touched" ] || echo "no live-update patch was applied"
for key in $(printf '%s\n' $reseed | sort -u); do
  echo "rebuilding the $key database from its committed seed"; bash scripts/seed.sh "$key"
done
while IFS=$'\t' read -r key dir <&3; do
  server="$dir/synapse_auto_server.py"
  case " $touched " in
    *" $key "*) ;;
    *) if git diff --quiet -- "$server"; then continue; fi ;;
  esac
  bash scripts/build_servers.sh "$key" --discover
  # The rebuild rewrites the scan cache's timestamp; when the server itself is back to the committed one, keep the committed cache.
  if git diff --quiet -- "$server"; then
    git checkout -- "$dir/.synapse/surface_cache.json"
    echo "$key server is identical to the committed one"
  else
    echo "$key server differs from the committed one:" >&2; git diff --stat -- "$server" >&2; exit 1
  fi
done 3< <("$PY" scripts/live_updates.py dirs)
sha256sum -c --quiet tests/baseline_sha256.txt && echo "plant sources match the baseline"
"$PY" scripts/check_update.py snapshot
