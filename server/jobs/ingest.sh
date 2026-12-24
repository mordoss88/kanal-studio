#!/usr/bin/env bash
# Moves handed-over videos into Releases. Cheap when there is nothing to do.
. "$(dirname "$0")/common.sh"
if ! git ls-tree -r --name-only origin/media-inbox 2>/dev/null | grep -q '^inbox/'; then echo "inbox empty"; exit 0; fi
export GITHUB_REPOSITORY=mordoss88/kanal-studio
if [ -n "$LIVE" ]; then python -m autopilot.ingest; else python -m autopilot.ingest --dry-run; fi
