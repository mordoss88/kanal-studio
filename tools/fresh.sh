#!/bin/bash
# Run a READ-ONLY autopilot command from a fresh checkout of the repo's main branch.
#   bash tools/fresh.sh runway            (also: stats, due, comments new ...)
# Why: videos live only in data/videos of this repo (2026-12-16, one list). The code copy in project
# files has no video list, so scheduled Claude tasks call this instead. Tokens stay in project files.
# Posting commands are refused here: a result written in this throwaway checkout would be lost, and
# GitHub Actions (post.yml) is the only poster.
set -euo pipefail
case "${1:-}" in
  post|run|queue|plan|tiktok-early|stories|"") echo "fresh.sh: '${1:-}' is not allowed here (posting runs in GitHub Actions; read-only commands only)" >&2; exit 2;;
esac
SRC="${KANAL_REPO:-/home/user/kanal-studio}"
DIR="${KANAL_FRESH:-/tmp/kanal-studio-fresh}"
[ -d "$SRC/.git" ] || { echo "fresh.sh: no clone at $SRC (the session needs the kanal-studio repo)" >&2; exit 3; }
git -C "$SRC" fetch -q origin main
rm -rf "$DIR"; mkdir -p "$DIR"
git -C "$SRC" archive FETCH_HEAD | tar -x -C "$DIR"
RUN="${KANAL_RUNNING_COPY:-/mnt/project-files/tools/autopilot}"
cd "$DIR"
AUTOPILOT_SECRETS="${AUTOPILOT_SECRETS:-$RUN/secrets/tokens.json}" \
AUTOPILOT_STATE_DIR="${AUTOPILOT_STATE_DIR:-$RUN/state}" \
AUTOPILOT_RUNLOG="${AUTOPILOT_RUNLOG:-$RUN/runs.log}" \
exec python3 -m autopilot "$@"
