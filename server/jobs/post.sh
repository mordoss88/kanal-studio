#!/usr/bin/env bash
# Posts what is due. post.sh | post.sh early (TikTok inbox) | post.sh now (INPUT_VIDEO, the Post it button)
. "$(dirname "$0")/common.sh"
MODE="${1:-post}"
if [ "$MODE" != now ] && [ "$BOX_CAUSE" = timer ]; then
  WHY="$(python -m autopilot.due "$MODE")"
  [ -n "$WHY" ] || { echo "nothing due"; exit 0; }
  echo "due: $WHY"
fi
logins
case "$MODE" in
  now) [ -n "${INPUT_VIDEO:-}" ] || { echo "no video given"; exit 1; }; ARGS=(--now "$INPUT_VIDEO") ;;
  early) ARGS=(--early) ;;
  *) ARGS=() ;;
esac
FLAG=(); [ -n "$LIVE" ] && FLAG=(--live)
CODE=0
python -m autopilot.actions_post "${ARGS[@]}" "${FLAG[@]}" || CODE=$?
if [ "$MODE" = post ]; then python -m autopilot.fb_posts "${FLAG[@]}" || CODE=$?; fi
commit "post: results $(date -u +%FT%H:%MZ)" data/videos data/fb_posts data/state || CODE=$?   # also after a failed post
if [ "$CODE" = 0 ]; then
  if [ -n "$LIVE" ]; then python -m autopilot.alerts post-ok || true; fi
else
  RUN_URL="server run $BOX_RUN_ID (on the server: box log $BOX_RUN_ID)" python -m autopilot.alerts post-failed || true
fi
exit "$CODE"
