#!/usr/bin/env bash
# Scheduled check that "Ask it live" is still up while the entry is being judged (cron, every 15 minutes).
# Quiet when all is well. Speaks once when the state changes: the API stopped answering, the page lost its title, or
# asking closed (budget used up, or the STOP file). A stopped container is started again. Never asks a question.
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
case "$page" in
  *"Shortage Bridge: ask it live"*) ;;
  *) state=page; say="Shortage Bridge /ask: the page no longer shows its title ($URL/ask). Judges cannot reach Ask it live. Fix: cd ~/shortage-bridge && bash deploy/deploy.sh --status, then redeploy the viewer." ;;
esac
case "$health" in
  *'"ok":true'*'"open":true'*) ;;
  *'"ok":true'*) [ "$state" != ok ] || { state=closed; say="Shortage Bridge /ask: asking is closed (budget in config/ask.toml used up, or state/ask-live/ask/STOP exists). The page says so and points to the recorded runs. To reopen: raise limits.usd_total and run bash deploy/ask/deploy.sh, or remove the STOP file."; } ;;
  *) state=api
     docker start "$NAME" >/dev/null 2>&1 || true
     say="Shortage Bridge /ask: the API does not answer ($URL/api/ask/health), so judges see 'not available' and the recorded runs. Container start was tried. Fix: cd ~/shortage-bridge && bash deploy/ask/deploy.sh --status; docker logs --tail 50 $NAME." ;;
esac
last=$(cat "$STAMP" 2>/dev/null || echo ok)
if [ "$state" != "$last" ]; then
  echo "$state" > "$STAMP"
  if [ "$state" = ok ]; then "$NOTIFY" "Shortage Bridge /ask is back: the API answers and asking is open." info
  elif [ "$state" = closed ]; then "$NOTIFY" "$say" info
  else "$NOTIFY" "$say" warn; fi
fi
exit 0
