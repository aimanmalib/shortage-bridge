#!/usr/bin/env bash
# Deploy "Ask it live" (config/ask.toml): one container `shortage-bridge-ask` on the shared `coolify` network that answers
# https://shortage-bridge.sasateguh.com/api/ask/*. The page itself is static and ships with the viewer (deploy/deploy.sh).
#
#   bash deploy/ask/deploy.sh            stage from a clean `git archive HEAD`, build, self-test offline, swap, route, verify
#   bash deploy/ask/deploy.sh --undur    go back to the image in deploy/ASK_PREVIOUS_TAG
#   bash deploy/ask/deploy.sh --buang    take asking down: remove the route and the container (viewer and page stay)
#   bash deploy/ask/deploy.sh --status   live tag, rollback tag, public health
#
# The Anthropic key is read from .env here and handed to the container's environment; it is not in the image, the
# context or this script's output. Usage counters and run traces live in state/ask-live/ (git-ignored, bind-mounted).
# Stop asking without a deploy: touch state/ask-live/ask/STOP (config/ask.toml [service] stop_file).
set -euo pipefail
cd "$(dirname "$0")/../.."

NAME=shortage-bridge-ask
HOST_NAME="${SB_HOST:-shortage-bridge.sasateguh.com}"
URL="https://$HOST_NAME"
ROUTE_SRC=deploy/shortage-bridge-ask.traefik.yaml
ROUTE_DST=coolify-proxy:/traefik/dynamic/shortage-bridge-ask.yaml
STATE_DIR="$PWD/state/ask-live"
MIN_FREE_GB="${MIN_FREE_GB:-20}"     # shared disk: below this, do not build
CPUS="${SB_ASK_CPUS:-1}"
MEMORY="${SB_ASK_MEMORY:-768m}"
HEALTH_WAIT_S="${HEALTH_WAIT_S:-90}"
PUBLIC_TRIES="${PUBLIC_TRIES:-6}"
CURRENT=deploy/ASK_CURRENT_TAG
PREVIOUS=deploy/ASK_PREVIOUS_TAG

source deploy/lib.sh   # fail, step, label, hold, wait_healthy, release, rollback, free_disk_or_fail, ours_or_fail
# Read-only root. /tmp holds each run's temporary copy of both plants and is emptied with it.
RUN_FS=(--read-only --tmpfs /tmp:size=128m --user "$(id -u):$(id -g)")

status() {
  echo "live     : $(docker inspect -f '{{.Config.Image}} {{.State.Health.Status}}' "$NAME" 2>/dev/null || echo none)"
  echo "current  : $(cat "$CURRENT" 2>/dev/null || echo -)"
  echo "previous : $(cat "$PREVIOUS" 2>/dev/null || echo -) (holder: $(label "$NAME-undur" sasateguh.tag))"
  echo "public   : $(curl -s -m 20 "$URL/api/ask/health" || echo unreachable) $URL/api/ask/health"
}

# Without a network and without a key: the service starts closed, lists its questions, and the self-test builds a run's
# copy with the live update, starts both plant apps and opens both MCP servers. No model can be reached from here.
test_image() {
  local tag="$1" probe="$NAME-uji" ok=0
  docker rm -fv "$probe" >/dev/null 2>&1 || true
  docker run -d --name "$probe" --network none "${RUN_FS[@]}" --tmpfs /app/state:uid="$(id -u)",gid="$(id -g)" \
    --cpus "$CPUS" --memory "$MEMORY" "$NAME:$tag" >/dev/null
  if wait_healthy "$probe"; then
    docker exec "$probe" python -c '
import json, urllib.request
from deploy.ask.app import load_config
port = load_config()["service"]["port"]
cfg = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ask/config", timeout=5))
assert len(cfg["questions"]) >= 8 and cfg["remaining"]["open"] is False, cfg["remaining"]
' && docker exec "$probe" python -m deploy.ask --selftest || ok=1
  else
    ok=1
  fi
  [ "$ok" = 0 ] || docker logs --tail 30 "$probe" 2>&1 | sed 's/^/  | /' >&2
  docker rm -fv "$probe" >/dev/null 2>&1 || true
  return "$ok"
}

run_container() {  # $1 = tag
  local key
  key=$(sed -n 's/^ANTHROPIC_API_KEY=//p' .env 2>/dev/null | head -n 1 | tr -d "\"'")
  [ -n "$key" ] || { echo "  .env has no ANTHROPIC_API_KEY: the service would start closed" >&2; return 1; }
  mkdir -p "$STATE_DIR"
  docker rm -fv "$NAME" >/dev/null 2>&1 || true
  ANTHROPIC_API_KEY="$key" docker run -d --name "$NAME" --network coolify --restart unless-stopped --cpus "$CPUS" --memory "$MEMORY" \
    "${RUN_FS[@]}" -v "$STATE_DIR:/app/state" -e ANTHROPIC_API_KEY \
    --label sasateguh.projek=shortage-bridge --label "sasateguh.tag=$1" "$NAME:$1" >/dev/null
}

verify_public() {
  local i body
  for i in $(seq "$PUBLIC_TRIES"); do
    body=$(curl -s -m 20 "$URL/api/ask/health" || true)
    echo "  [$i] $URL/api/ask/health → ${body:-no answer}"
    case "$body" in *'"ok":true'*) return 0 ;; esac
    sleep 10
  done
  return 1
}

swap_to() {  # $1 = tag; leaves the container healthy and routed, or returns 1
  run_container "$1" && wait_healthy "$NAME" || return 1
  docker cp "$ROUTE_SRC" "$ROUTE_DST" >/dev/null
  verify_public
}

buang() {
  step "remove the route, then the container"
  docker exec coolify-proxy rm -f /traefik/dynamic/shortage-bridge-ask.yaml
  docker rm -fv "$NAME" >/dev/null 2>&1 || true
  echo "asking is down: $URL/ask now says so and points to the recorded runs; state/ask-live/ is kept"
}

deploy() {
  [ -z "$(git status --porcelain)" ] || fail "working tree is dirty; commit first (the image is built from HEAD)"
  step "disk"
  free_disk_or_fail "$MIN_FREE_GB"
  step "container name"
  ours_or_fail
  [ -n "$(sed -n 's/^ANTHROPIC_API_KEY=//p' .env 2>/dev/null | head -n 1)" ] || fail ".env has no ANTHROPIC_API_KEY"

  local tag
  tag="$(git rev-parse --short HEAD)-$(date -u +%Y%m%d%H%M)"
  step "stage from git archive HEAD"
  CTX=$(mktemp -d); trap 'rm -rf "$CTX"' EXIT   # global: the EXIT trap runs after this function has returned
  git archive HEAD requirements.txt agent eval scripts config systems patches deploy/ask \
    runs/servers runs/tools-A.json runs/tools-B.json | tar -x -C "$CTX"
  cp "$CTX/deploy/ask/dockerignore" "$CTX/.dockerignore"
  ! find "$CTX" -name '.env' -o -name '*.sqlite' | grep -q . || fail "the staged context holds a .env or a database"
  step "build $NAME:$tag"
  # Both base images (python:3.12-slim, node:22-bookworm-slim for Synapse) are already on this host: build locally.
  BINA_IMEJ_LOKAL="${BINA_IMEJ_LOKAL:-1}" "$HOME/bin/bina-imej.sh" -t "$NAME:$tag" -f "$CTX/deploy/ask/Dockerfile" "$CTX" 2>&1 | tail -3
  docker image inspect "$NAME:$tag" >/dev/null 2>&1 || fail "image $NAME:$tag missing after build"

  step "test image offline (no network, no key)"
  test_image "$tag" || fail "image test failed; live container untouched"

  release "$tag"
  status
}

case "${1:-}" in
  "") deploy ;;
  --undur) rollback ;;
  --buang) buang ;;
  --status) status ;;
  *) echo "usage: bash deploy/ask/deploy.sh [--undur|--buang|--status]" >&2; exit 2 ;;
esac
