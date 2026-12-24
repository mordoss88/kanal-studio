#!/usr/bin/env bash
# Pulls stats, builds the dashboard and deploys it. Dry: builds only, and on the timer just every 6 h (YouTube quota).
. "$(dirname "$0")/common.sh"
if [ -z "$LIVE" ] && [ "$BOX_CAUSE" = timer ] && [ $((10#$(date -u +%H) % 6)) != 0 ]; then echo "dry run: skipped this hour"; exit 0; fi
logins
if [ -n "$LIVE" ]; then
  python -m autopilot.publish_stats
  python -m autopilot.live_keys || echo "live_keys failed; the dashboard is deployed, live numbers wait for the next run"
else
  python -m autopilot.publish_stats --no-deploy
  python -m autopilot.live_keys --dry-run
fi
