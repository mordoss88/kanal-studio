"""One daily summary email instead of one per alert (Milos 2026-12-28: too many GitHub emails).

A new issue comment emails everyone on the issue; editing an issue's text emails nobody. So alerts
that can wait (QUIET) are written into the text of their own issue as dated entries, and once a day
send_if_due() posts what is new since the last summary as one comment on the issue labelled
daily-summary. It runs inside the hourly stats run (publish_stats), first one from 08:00 Belgrade.
TikTok inbox, failed or overdue posts and dead logins are not here: alerts.report still emails those
at once. Breakouts show on the dashboard (badge, "Doing better than usual") from the same stats run.

  python3 -m autopilot.digest    # print the summary that would go out now; sends nothing
"""
import os
import re
from datetime import datetime, timedelta, timezone

from . import store

LABEL = "daily-summary"
FROM_HOUR = 8            # Belgrade
KEEP = timedelta(days=4)
MAX_BYTES = 60000        # an issue's text holds 65,536 characters
# label -> (heading, lines shown in the summary, only the newest entry counts)
QUIET = {"alert-breakout": ("Doing better than usual", 25, False),
         "alert-comments": ("New comments", 15, False),
         "alert-runway": ("Low stock", 15, True),
         "trends": ("Trends", 15, True),
         "weekly-picks": ("Weekly picks", 40, True)}
ENTRY = re.compile(r"<!-- entry (\S+) -->\n")
SENT = re.compile(r"<!-- sent (\S+) -->")
INTRO = "Newest first. Changes here send no email; what is new goes into the daily summary."


def _now():
    return datetime.now(timezone.utc)


def entries(text):
    """[(time, text)] of an issue's text, in the order written (newest first)."""
    parts = ENTRY.split((text or "").replace("\r\n", "\n"))
    return [(datetime.fromisoformat(t), b.strip()) for t, b in zip(parts[1::2], parts[2::2])]


def add(text, body, now=None):
    """The issue text with body as its newest entry; old entries drop out by age and size."""
    now = now or _now()
    # viewers' comments are quoted in here: they must not be able to fake an entry
    rows = [(now, body.replace("<!--", "&lt;!--"))] + [e for e in entries(text) if now - e[0] < KEEP]
    out = INTRO
    for i, (at, b) in enumerate(rows):
        block = f"\n\n<!-- entry {at.isoformat(timespec='seconds')} -->\n{b}"
        if len((out + block).encode()) > MAX_BYTES:
            if i == 0:
                out += block.encode()[:MAX_BYTES - 1000].decode(errors="ignore") + "\n\n(cut, too long)"
            break
        out += block
    return out


def _latest_per_link(lines):
    """A video alerted again as it climbs is listed once, with its newest numbers (lines: newest first)."""
    seen, out = set(), []
    for ln in lines:
        m = re.search(r"\]\((\S+?)\)", ln)
        if m and m.group(1) in seen:
            continue
        if m:
            seen.add(m.group(1))
        out.append(ln)
    return out


def compose(issues, since):
    """issues: {label: issue json}. Returns (parts for the title, body), or (None, None) if nothing is new."""
    names, out = [], []
    for label, (head, cap, newest_only) in QUIET.items():
        issue = issues.get(label)
        new = [b for at, b in entries((issue or {}).get("body")) if at > since]
        if not new:
            continue
        if newest_only:
            lines = [ln for ln in new[0].split("\n") if ln.strip()]
        else:
            lines = [ln for b in new for ln in b.split("\n") if ln.startswith("- ")]
        if label == "alert-breakout":
            lines = _latest_per_link(lines)
        out += [f"## {head}", ""]
        lines = lines[:cap]
        while lines and lines[-1].startswith("#"):   # a heading whose list was cut off
            lines.pop()
        for ln in lines:   # headings need a blank line around them
            out += ["", ln, ""] if ln.startswith("#") else [ln]
        out += ["", f"[Full list]({issue['html_url']})", ""]
        names.append(head.lower())
    return (names, "\n".join(out).strip()) if out else (None, None)


def _issue(slug, label, state="all"):
    from . import alerts
    found = alerts.gh_api(f"repos/{slug}/issues?labels={label}&state={state}&per_page=1")
    return found[0] if found else None


def send_if_due(now=None, dry=False):
    from . import alerts
    slug = os.environ.get("GITHUB_REPOSITORY")
    if not slug:
        return "no GITHUB_REPOSITORY, skipped"
    now = now or _now()
    today = now.astimezone(store.TZ)
    if today.hour < FROM_HOUR and not dry:
        return "before 08:00"
    home = _issue(slug, LABEL)
    m = SENT.search((home or {}).get("body") or "")
    since = datetime.fromisoformat(m.group(1)) if m else now - timedelta(days=1)
    if m and since.astimezone(store.TZ).date() >= today.date() and not dry:
        return "already sent today"
    names, body = compose({label: _issue(slug, label) for label in QUIET}, since)
    if not body:
        return "nothing new"
    title = f"Daily summary {today:%Y-%m-%d}: {', '.join(names)}"
    if dry:
        return f"{title}\n\n{body}"
    mark = f"<!-- sent {now.isoformat(timespec='seconds')} -->"
    if home:
        n = home["number"]
        alerts.gh_api(f"repos/{slug}/issues/{n}/comments", "POST", body=body)
        text = home.get("body") or ""
        alerts.gh_api(f"repos/{slug}/issues/{n}", "PATCH", title=title,
                      body=SENT.sub(mark, text) if m else f"{text}\n\n{mark}")
    else:
        alerts.gh_api(f"repos/{slug}/issues", "POST", title=title, body=f"{body}\n\n{mark}", labels=[LABEL],
                      assignees=[os.environ.get("ALERT_ASSIGNEE", "mordoss88")])
    return f"sent: {title}"


if __name__ == "__main__":
    print(send_if_due(dry=True))
