# Sourced by the job scripts: Python, logins and the LIVE switch. Server secrets it reads:
# TOKENS_JSON, NETLIFY_AUTH_TOKEN, GH_TOKEN (this repo: contents + issues), KANAL_LIVE ("1" = live).
set -euo pipefail
LIVE=""; [ "${KANAL_LIVE:-0}" = "1" ] && LIVE=1

VENV="$BOX_DATA/venv"
( flock 9; [ -x "$VENV/bin/python" ] && "$VENV/bin/python" -c "import requests" 2>/dev/null \
    || { python3 -m venv "$VENV" && "$VENV/bin/pip" install -q requests; } ) 9>"$BOX_DATA/venv.lock"
export PATH="$VENV/bin:$PATH"

export AUTOPILOT_RUNNER=actions AUTOPILOT_RUNLOG=data/state/runs.log
export AUTOPILOT_PROJECT_ROOT="$BOX_TMP/project" AUTOPILOT_MEDIA_CACHE="$BOX_TMP/media" AUTOPILOT_SECRETS="$BOX_TMP/login/tokens.json"
export NETLIFY_SITE_ID=9782407f-a90a-4416-97a0-52d2cf7d31fc
if [ -n "$LIVE" ]; then export GITHUB_REPOSITORY=mordoss88/kanal-studio; else unset GITHUB_REPOSITORY; fi   # dry: alerts are printed

logins() {
  mkdir -p "$BOX_TMP/login"
  (umask 077; printf '%s' "$TOKENS_JSON" > "$AUTOPILOT_SECRETS")
  # Dry runs never get the TikTok logins: using one can end the login that GitHub still posts with.
  export TIKTOK_TOKENS_FILE="$BOX_DATA/tiktok.json"
  if [ -n "$LIVE" ] && [ -s "$TIKTOK_TOKENS_FILE" ]; then
    TIKTOK_TOKENS="$(cat "$TIKTOK_TOKENS_FILE")" python -m autopilot.tiktok_tokens merge
    trap 'python -m autopilot.tiktok_tokens save' EXIT
  else
    TIKTOK_TOKENS="" python -m autopilot.tiktok_tokens merge
    export AUTOPILOT_SKIP=tiktok
    echo "TikTok skipped (dry run, or no TikTok login on this server)"
  fi
}

# commit "message" path...: push results to main; does nothing in a dry run
commit() {
  local msg="$1"; shift
  if [ -z "$LIVE" ]; then echo "dry run: not saving '$msg'"; return 0; fi
  git config user.name kanal-studio
  git config user.email kanal-studio@users.noreply.github.com
  mkdir -p data/state
  git add -f -- "$@"
  git diff --cached --quiet && return 0
  git commit -qm "$msg"
  local i
  for i in 1 2 3 4; do
    git pull -q --rebase origin main && git push -q origin HEAD:main && return 0
    sleep $((i * 3))
  done
  echo "could not push results to main"; return 1
}
