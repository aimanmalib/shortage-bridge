#!/usr/bin/env bash
# Scheduled check that "Ask it live" is still up while the entry is being judged (cron, every 15 minutes).
# Quiet when all is well. Speaks once when the state changes: the page lost its title, the API or its worker stopped
# (the container is restarted), asking is closed, the budget or today's limit is used up, 70 % of the budget is spent,
# or the last two runs ended on an error. Reads /api/ask/health only; it never asks a question.
set -u
cd "$(dirname "$0")/../.." || exit 0
URL="${SB_URL:-https://shortage-bridge.sasateguh.com}"
NAME=shortage-bridge-ask
STAMP=state/ask-live/check.state
NOTIFY="${NOTIFY:-$HOME/bin/notify.sh}"
mkdir -p state/ask-live

get() { curl -fsS --max-time 20 "$1" 2>/dev/null || { sleep 20; curl -fsS --max-time 20 "$1" 2>/dev/null; }; }
health=$(get "$URL/api/ask/health" || true)
page=$(get "$URL/ask" || true)
state=ok; say=""
has() { case "$health" in *"$1"*) return 0 ;; esac; return 1; }
share=$(printf '%s' "$health" | sed -n 's/.*"spent_share":\([0-9.]*\).*/\1/p')
case "$page" in
  *"Shortage Bridge: ask it live"*) ;;
  *) state=page; say="Shortage Bridge /ask: the page no longer shows its title ($URL/ask). Judges cannot reach Ask it live. Fix: cd ~/shortage-bridge && bash deploy/deploy.sh --status, then redeploy the viewer." ;;
esac
if [ "$state" = ok ]; then
  if ! has '"ok":true'; then
    state=api
    docker restart "$NAME" >/dev/null 2>&1 || docker start "$NAME" >/dev/null 2>&1 || true
    say="Shortage Bridge /ask: the API does not answer or its worker stopped ($URL/api/ask/health), so judges see 'not available' and the recorded runs. A container restart was tried. Fix: cd ~/shortage-bridge && bash deploy/ask/deploy.sh --status; docker logs --tail 50 $NAME."
  elif ! has '"open":true'; then
    state=closed; say="Shortage Bridge /ask: asking is closed (state/ask-live/ask/STOP exists, or the service started without a key). The page says so and points to the recorded runs. To reopen: remove the STOP file, or run bash deploy/ask/deploy.sh."
  elif has '"budget":false'; then
    state=budget; say="Shortage Bridge /ask: the model budget in config/ask.toml (limits.usd_total) is used up, so judges are told asking is over and sent to the recorded runs. To reopen: raise limits.usd_total, commit, then bash deploy/ask/deploy.sh."
  elif has '"day":0,'; then
    state=day; say="Shortage Bridge /ask: today's question limit (config/ask.toml limits.per_day) is reached; asking reopens at 00:00 UTC. To allow more now: raise limits.per_day, commit, then bash deploy/ask/deploy.sh."
  elif has '"failing":true'; then
    state=failing; say="Shortage Bridge /ask: the last two live runs ended on an error (the model key, its credit, or the plant apps). Judges see a failed run and the recorded-runs link. Check: docker logs --tail 50 $NAME."
  elif [ -n "$share" ] && [ "$(printf '%s\n' "$share" 0.7 | sort -g | head -n 1)" = 0.7 ]; then
    state=budget70; say="Shortage Bridge /ask: $share of the model budget (config/ask.toml limits.usd_total) is spent. Asking stops when it is used up. To keep it open through judging: raise limits.usd_total, commit, then bash deploy/ask/deploy.sh."
  fi
fi
last=$(cat "$STAMP" 2>/dev/null || echo ok)
if [ "$state" != "$last" ]; then
  echo "$state" > "$STAMP"
  if [ "$state" = ok ]; then "$NOTIFY" "Shortage Bridge /ask is back: the API answers and asking is open." info
  else "$NOTIFY" "$say" warn; fi
fi
exit 0
