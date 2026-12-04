# Shared by deploy/deploy.sh (the viewer) and deploy/ask/deploy.sh (Ask it live). Sourced, not run.
# The caller sets NAME (container and image name), CURRENT and PREVIOUS (tag files, host state) and HEALTH_WAIT_S, and
# defines swap_to <tag>, which leaves that tag running, healthy and routed or returns 1.

fail() { echo "deploy FAILED: $*" >&2; exit 1; }
step() { echo "· $*"; }
label() { docker inspect -f "{{index .Config.Labels \"$2\"}}" "$1" 2>/dev/null || true; }

hold() {  # keep the rollback image referenced by a stopped container so host pruning cannot delete it
  local prev
  prev=$(cat "$PREVIOUS" 2>/dev/null) || { echo "  no previous tag (first deploy): nothing to hold"; return 0; }
  docker image inspect "$NAME:$prev" >/dev/null 2>&1 || { echo "WARNING: $NAME:$prev not on disk; --undur will fail" >&2; return 1; }
  docker rm -fv "$NAME-undur" >/dev/null 2>&1 || true
  docker create --name "$NAME-undur" --network none --restart no --label sasateguh.peranan=undur \
    --label "sasateguh.tag=$prev" "$NAME:$prev" >/dev/null
  echo "  rollback held: $NAME:$prev"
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

# Put a freshly built and tested tag live. If the swap fails, go back to the tag that was live. Then record the tags,
# hold the rollback image and remove this project's older images (only $NAME:* tags, never a prune).
release() {  # $1 = tag
  local tag="$1" live_tag; live_tag=$(label "$NAME" sasateguh.tag)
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
  [ -n "$live_tag" ] && echo "$live_tag" > "$PREVIOUS"
  echo "$tag" > "$CURRENT"
  hold || echo "  live, but no rollback image held" >&2
  docker images "$NAME" --format '{{.Tag}}' \
    | grep -vxF -e "$tag" -e "$(cat "$PREVIOUS" 2>/dev/null || echo "$tag")" \
    | sed "s/^/$NAME:/" | xargs -r docker rmi >/dev/null 2>&1 || true
  echo "deploy done: $NAME:$tag"
}

rollback() {  # back to the tag in $PREVIOUS; the two tag files change places
  local prev cur; prev=$(cat "$PREVIOUS" 2>/dev/null) || fail "no $PREVIOUS"
  docker image inspect "$NAME:$prev" >/dev/null 2>&1 || fail "$NAME:$prev is not on disk"
  step "roll back to $NAME:$prev"
  swap_to "$prev" || fail "rollback image $prev is not healthy; see: docker logs $NAME"
  cur=$(cat "$CURRENT" 2>/dev/null || true)
  echo "$prev" > "$CURRENT"
  [ -n "$cur" ] && echo "$cur" > "$PREVIOUS"
  hold || true
  echo "rollback done: live $NAME:$prev"
}

free_disk_or_fail() {  # $1 = minimum free GB on / (the disk is shared with other projects)
  local free; free=$(df -BG --output=avail / | tail -1 | tr -dc 0-9)
  echo "  / free ${free}G (min ${1}G)"
  [ "$free" -ge "$1" ] || fail "only ${free}G free on /"
}

ours_or_fail() {  # refuse to replace a container of the same name that another project owns
  if docker inspect "$NAME" >/dev/null 2>&1 && [ "$(label "$NAME" sasateguh.projek)" != shortage-bridge ]; then
    fail "a container named $NAME exists and is not ours"
  fi
}
