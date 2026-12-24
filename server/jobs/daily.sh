#!/usr/bin/env bash
# comments | runway | trends | ideas | picks: the small daily and weekly checks
. "$(dirname "$0")/common.sh"
export AUTOPILOT_STATE_DIR=data/state
case "$1" in
  ideas) python -m autopilot.ideas --save; commit "ideas: queue $(date -u +%F)" data/ideas.json ;;
  runway) logins; python -m autopilot.alerts runway ;;
  comments) logins; python -m autopilot.alerts comments; commit "comments: seen list $(date -u +%F)" data/state ;;
  picks) logins; python -m autopilot.picks ${LIVE:+--report} ;;
  trends)
    # uses 1,000 of the 10,000 daily YouTube units, so a dry run happens only when asked for
    if [ -z "$LIVE" ] && [ "$BOX_CAUSE" = timer ]; then echo "dry run: skipped"; exit 0; fi
    logins; python -m autopilot.trends ${LIVE:+--report}
    commit "trends: scan $(date -u +%FT%H:%MZ)" data/state/trends_seen.json data/trends.json ;;
  *) echo "unknown check $1"; exit 1 ;;
esac
