#!/usr/bin/env bash
# Deploy the recorded-run viewer to https://shortage-bridge.sasateguh.com (PRD §4.7, KP8).
# One nginx container `shortage-bridge-web` on the shared `coolify` network; static files only, no model, no data store.
#
#   bash deploy/deploy.sh            stage viewer/ from a clean `git archive HEAD`, build with ~/bin/bina-imej.sh, test, swap, route, verify
#   bash deploy/deploy.sh --undur    go back to the image in deploy/PREVIOUS_TAG (held by the stopped container shortage-bridge-web-undur)
#   bash deploy/deploy.sh --status   live tag, rollback tag, public /healthz
#   bash deploy/deploy.sh --pegang   (re)hold the rollback image without deploying
#
# Tags are dated (<sha>-<UTC yyyymmddHHMM>). deploy/CURRENT_TAG and deploy/PREVIOUS_TAG are host state (gitignored), also read by
# the host cron that keeps rollback images (~/ops/depot/pegang-undur.conf line `shortage-bridge shortage-bridge-web`).
# Never prunes: only shortage-bridge-web:* tags other than current and previous are removed.
set -euo pipefail
cd "$(dirname "$0")/.."

NAME=shortage-bridge-web
HOST_NAME="${SB_HOST:-shortage-bridge.sasateguh.com}"
URL="https://$HOST_NAME"
ROUTE_SRC=deploy/shortage-bridge.traefik.yaml
ROUTE_DST=coolify-proxy:/traefik/dynamic/shortage-bridge.yaml
MIN_FREE_GB="${MIN_FREE_GB:-20}"     # shared disk: below this, do not build
CPUS="${SB_CPUS:-0.5}"
MEMORY="${SB_MEMORY:-128m}"
HEALTH_WAIT_S="${HEALTH_WAIT_S:-60}"
PUBLIC_TRIES="${PUBLIC_TRIES:-6}"    # a fresh route needs >= 3 x 10 s before it counts as failed

fail() { echo "deploy FAILED: $*" >&2; exit 1; }
step() { echo "· $*"; }
label() { docker inspect -f "{{index .Config.Labels \"$2\"}}" "$1" 2>/dev/null || true; }
# Read-only root; nginx writes only its pid, temp bodies and cache.
RUN_FS=(--read-only --tmpfs /tmp --tmpfs /run --tmpfs /var/cache/nginx)

hold() {  # keep the rollback image referenced by a stopped container so host pruning cannot delete it
  local prev
  prev=$(cat deploy/PREVIOUS_TAG 2>/dev/null) || { echo "  no PREVIOUS_TAG (first deploy): nothing to hold"; return 0; }
  docker image inspect "$NAME:$prev" >/dev/null 2>&1 || { echo "WARNING: $NAME:$prev not on disk; --undur will fail" >&2; return 1; }
  docker rm -fv "$NAME-undur" >/dev/null 2>&1 || true
  docker create --name "$NAME-undur" --network none --restart no --label sasateguh.peranan=undur \
    --label "sasateguh.tag=$prev" "$NAME:$prev" >/dev/null
  echo "  rollback held: $NAME:$prev"
}

status() {
  echo "live     : $(docker inspect -f '{{.Config.Image}} {{.State.Health.Status}}' "$NAME" 2>/dev/null || echo none)"
  echo "current  : $(cat deploy/CURRENT_TAG 2>/dev/null || echo -)"
  echo "previous : $(cat deploy/PREVIOUS_TAG 2>/dev/null || echo -) (holder: $(label "$NAME-undur" sasateguh.tag))"
  echo "public   : $(curl -s -m 20 -o /dev/null -w '%{http_code}' "$URL/healthz" || echo 000) $URL/healthz"
}

wait_healthy() {
  local start h; start=$(date +%s)
  while :; do
    h=$(docker inspect -f '{{.State.Health.Status}}' "$1" 2>/dev/null || echo missing)
    [ "$h" = healthy ] && return 0
    case "$h" in unhealthy|missing) echo "  $1: $h"; return 1 ;; esac
    [ $(( $(date +%s) - start )) -lt "$HEALTH_WAIT_S" ] || { echo "  $1: timed out ($h)"; return 1; }
    sleep 2
  done
}

# Run the image without a network and probe it from inside before it replaces anything.
test_image() {
  local tag="$1" probe="$NAME-uji" ok=0
  docker rm -fv "$probe" >/dev/null 2>&1 || true
  docker run -d --name "$probe" --network none "${RUN_FS[@]}" --cpus "$CPUS" --memory "$MEMORY" "$NAME:$tag" >/dev/null
  if wait_healthy "$probe"; then
    docker exec "$probe" sh -c '
      set -e
      get() { wget -q -S -O - "http://127.0.0.1:8080$1" 2>&1; }
      get / | grep -q "Cache-Control: no-cache, no-transform"
      get / | grep -q "viewer.css?v="
      get / | grep -q "X-Content-Type-Options: nosniff"
      get /robots.txt | grep -q "User-agent: WhatsApp"
      get /data/index.json | grep -q "Cache-Control: no-cache"
      get /locales/ms.json >/dev/null
      get /og.png >/dev/null
      ! wget -q -O /dev/null http://127.0.0.1:8080/.env 2>/dev/null
    ' || ok=1
  else
    ok=1
  fi
  [ "$ok" = 0 ] || docker logs --tail 20 "$probe" 2>&1 | sed 's/^/  | /' >&2
  docker rm -fv "$probe" >/dev/null 2>&1 || true
  return "$ok"
}

run_container() {  # $1 = tag
  docker rm -fv "$NAME" >/dev/null 2>&1 || true
  docker run -d --name "$NAME" --network coolify --restart unless-stopped --cpus "$CPUS" --memory "$MEMORY" "${RUN_FS[@]}" \
    --label sasateguh.projek=shortage-bridge --label "sasateguh.tag=$1" "$NAME:$1" >/dev/null
}

verify_public() {
  local i code
  for i in $(seq "$PUBLIC_TRIES"); do
    code=$(curl -s -m 20 -o /dev/null -w '%{http_code}' "$URL/healthz" || echo 000)
    echo "  [$i] $URL/healthz → $code"
    [ "$code" = 200 ] && return 0
    sleep 10
  done
  return 1
}

swap_to() {  # $1 = tag; leaves the container healthy and routed, or returns 1
  run_container "$1" && wait_healthy "$NAME" || return 1
  docker cp "$ROUTE_SRC" "$ROUTE_DST" >/dev/null
  verify_public
}

undur() {
  local prev cur; prev=$(cat deploy/PREVIOUS_TAG 2>/dev/null) || fail "no deploy/PREVIOUS_TAG"
  docker image inspect "$NAME:$prev" >/dev/null 2>&1 || fail "$NAME:$prev is not on disk"
  step "roll back to $NAME:$prev"
  swap_to "$prev" || fail "rollback image $prev is not healthy; see: docker logs $NAME"
  cur=$(cat deploy/CURRENT_TAG 2>/dev/null || true)
  echo "$prev" > deploy/CURRENT_TAG
  [ -n "$cur" ] && echo "$cur" > deploy/PREVIOUS_TAG
  hold || true
  echo "rollback done: live $NAME:$prev"
}

deploy() {
  [ -z "$(git status --porcelain)" ] || fail "working tree is dirty; commit first (the image is built from HEAD)"
  step "disk"
  local free; free=$(df -BG --output=avail / | tail -1 | tr -dc 0-9)
  echo "  / free ${free}G (min ${MIN_FREE_GB}G)"
  [ "$free" -ge "$MIN_FREE_GB" ] || fail "only ${free}G free on /"
  step "DNS"
  [ -n "$(dig +short "$HOST_NAME" @1.1.1.1)" ] || fail "$HOST_NAME does not resolve; create the record before the route (letsencrypt HTTP-01)"
  step "container name"
  if docker inspect "$NAME" >/dev/null 2>&1 && [ "$(label "$NAME" sasateguh.projek)" != shortage-bridge ]; then
    fail "a container named $NAME exists and is not ours"
  fi
  python3 "$HOME/ops/rangkaian/semak-alias.py" --senyap >/dev/null 2>&1 || echo "  note: semak-alias reports findings (run it to see them)"

  local tag
  tag="$(git rev-parse --short HEAD)-$(date -u +%Y%m%d%H%M)"
  step "stage viewer/ from git archive HEAD"
  # Globals, not locals: the EXIT trap runs after this function has returned.
  CTX=$(mktemp -d); SRC=$(mktemp -d); trap 'rm -rf "$CTX" "$SRC"' EXIT
  git archive HEAD viewer deploy docs/deck.pdf | tar -x -C "$SRC"
  python3 "$SRC/deploy/stage.py" "$SRC/viewer" "$CTX/site" "$SRC/docs/deck.pdf"
  cp "$SRC/deploy/Dockerfile" "$SRC/deploy/nginx.conf" "$SRC/deploy/headers.conf" "$SRC/deploy/.dockerignore" "$CTX/"
  step "build $NAME:$tag"
  # The base image is pinned and already on this host: build locally rather than on the remote builder.
  BINA_IMEJ_LOKAL="${BINA_IMEJ_LOKAL:-1}" "$HOME/bin/bina-imej.sh" -t "$NAME:$tag" "$CTX" 2>&1 | tail -3
  docker image inspect "$NAME:$tag" >/dev/null 2>&1 || fail "image $NAME:$tag missing after build"

  step "test image offline"
  test_image "$tag" || fail "image test failed; live container untouched"

  local live_tag; live_tag=$(label "$NAME" sasateguh.tag)
  step "swap to $NAME:$tag"
  if ! swap_to "$tag"; then
    echo "deploy FAILED after the swap" >&2
    docker logs --tail 20 "$NAME" 2>&1 | sed 's/^/  | /' >&2 || true
    if [ -n "$live_tag" ] && docker image inspect "$NAME:$live_tag" >/dev/null 2>&1; then
      step "auto rollback to $NAME:$live_tag"
      swap_to "$live_tag" || echo "auto rollback also failed; see: docker logs $NAME" >&2
    fi
    exit 1
  fi
  [ -n "$live_tag" ] && echo "$live_tag" > deploy/PREVIOUS_TAG
  echo "$tag" > deploy/CURRENT_TAG
  hold || echo "  live, but no rollback image held" >&2
  docker images "$NAME" --format '{{.Tag}}' \
    | grep -vxF -e "$tag" -e "$(cat deploy/PREVIOUS_TAG 2>/dev/null || echo "$tag")" \
    | sed "s/^/$NAME:/" | xargs -r docker rmi >/dev/null 2>&1 || true
  echo "deploy done: $NAME:$tag"
  status
}

case "${1:-}" in
  "") deploy ;;
  --undur) undur ;;
  --status) status ;;
  --pegang) hold ;;
  *) echo "usage: bash deploy/deploy.sh [--undur|--status|--pegang]" >&2; exit 2 ;;
esac
