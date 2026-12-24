#!/usr/bin/env bash
# box calls this when a job starts failing or works again. Posting has its own alert (post.sh).
. "$(dirname "$0")/common.sh"
case "$BOX_JOB" in post|early|post-now) exit 0 ;; esac
python - <<'PY'
import os
from autopilot import alerts
job, bad = os.environ["BOX_JOB"], os.environ["BOX_EVENT"] == "failed"
body = (f"The {job} job failed on the server (run {os.environ['BOX_RUN_ID']}, {os.environ['BOX_STATUS']}).\n\n"
        "```\n" + os.environ["BOX_LOG_TAIL"].replace("```", "'''") + "\n```")
print(alerts.report(f"alert-server-{job}", f"Server: {job} job is failing", body, bad))
PY
