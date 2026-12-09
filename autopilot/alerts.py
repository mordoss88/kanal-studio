"""Daily checks for GitHub Actions that report through GitHub issues (no Claude).

  python3 -m autopilot.alerts runway     # runway.yml: low schedule / low material
  python3 -m autopilot.alerts comments   # comments.yml: new Meta comments to look at

Each check keeps one open issue per label (alert-runway, alert-comments). A problem
opens the issue or adds a comment to it, which notifies Milos through the GitHub app;
when the runway is fine again its issue is closed. Comments are only listed, never
liked, answered or hidden here (rules in comments.py). Without GITHUB_REPOSITORY
(e.g. locally) it prints the issue text instead.
"""
import json
import os
import subprocess
import sys

from . import store


def gh_api(path, method="GET", **fields):
    args = ["gh", "api", "-X", method, path]
    for k, v in fields.items():
        if isinstance(v, list):
            args += sum([["-f", f"{k}[]={x}"] for x in v], [])
        else:
            args += ["-f", f"{k}={v}"]
    r = subprocess.run(args, capture_output=True, text=True, check=False)
    if r.returncode:
        raise SystemExit(f"gh api {method} {path} failed: {r.stderr.strip()}")
    return json.loads(r.stdout or "null")


def report(label, title, body, open_it):
    """Open/comment (open_it) or close the single open issue with this label."""
    slug = os.environ.get("GITHUB_REPOSITORY")
    if not slug:
        print(f"[{label}] {'OPEN' if open_it else 'ok'}: {title}\n{body}")
        return {"label": label, "open": open_it, "dry": True}
    found = gh_api(f"repos/{slug}/issues?labels={label}&state=open&per_page=1")
    issue = found[0]["number"] if found else None
    if open_it and issue:
        gh_api(f"repos/{slug}/issues/{issue}/comments", "POST", body=body)
        gh_api(f"repos/{slug}/issues/{issue}", "PATCH", title=title)
    elif open_it:
        issue = gh_api(f"repos/{slug}/issues", "POST", title=title, body=body,
                       labels=[label], assignees=[os.environ.get("ALERT_ASSIGNEE", "mordoss88")])["number"]
    elif issue:
        gh_api(f"repos/{slug}/issues/{issue}/comments", "POST", body="All good again, closing.")
        gh_api(f"repos/{slug}/issues/{issue}", "PATCH", state="closed")
    return {"label": label, "open": open_it, "issue": issue}


def runway_text(r):
    lines = []
    for x in r.get("low", []):
        lines.append(f"- **{x['profile']}** {x['platform']}: {x['days_left']} days left (last {x['last'] or 'none'})")
    for x in r.get("material_low", []):
        lines.append(f"- **{x['profile']}** material: {x['total_days']} days. Ask: {x['ask']}")
    for e in r.get("errors", []):
        lines.append(f"- error: {e}")
    return lines


def runway():
    from . import runway as R
    r = R.check()
    r["material"], r["material_low"] = R.material(r)
    lines = runway_text(r)
    today = r["today"]
    body = f"Runway check {today} (Belgrade):\n\n" + "\n".join(lines) if lines else ""
    return report("alert-runway", f"Runway low ({today})", body, bool(lines)), r


def comments():
    from . import comments as C
    res = C.new()
    rows = res["new"]
    if not rows:
        return {"label": "alert-comments", "new": 0}, res   # keep the issue open until Milos closes it
    lines = [f"{len(rows)} new comment(s) {store.now_local():%Y-%m-%d %H:%M}. Rules: like genuine ones, reply only "
             "to factual questions, never political ones, hide only with Milos's OK.", ""]
    for r in sorted(rows, key=lambda r: r.get("time") or "")[:60]:
        text = (r["text"] or "").replace("\n", " ")[:200]
        lines.append(f"- {r['page']} {r['platform']} `{r['id']}` on _{r['post'][:50]}_: {text}")
    out = report("alert-comments", f"New comments ({len(rows)})", "\n".join(lines), True)
    C.mark_seen([r["id"] for r in rows])   # listed once; the state file is committed back by the workflow
    return out, res


def post_failed():
    """post.yml failed: open/comment on one issue (phone push) with the run link."""
    url = os.environ.get("RUN_URL", "")
    body = (f"A posting run failed ({store.now_local():%Y-%m-%d %H:%M} Belgrade). Run: {url}\n\n"
            "Open the run's summary for the video and platform. Videos not posted stay queued and the next "
            "run (15 min later) retries platforms that are still missing.")
    return report("alert-post", "Posting problem: a post run failed", body, True)


def main(argv=None):
    which = (argv or sys.argv[1:] or [""])[0]
    if which == "runway":
        out, _ = runway()
    elif which == "comments":
        out, _ = comments()
    elif which == "post-failed":
        out = post_failed()
    else:
        raise SystemExit("usage: python3 -m autopilot.alerts runway|comments|post-failed")
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
