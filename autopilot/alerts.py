"""Daily checks for GitHub Actions that report through GitHub issues (no Claude).

  python3 -m autopilot.alerts runway     # runway.yml: low schedule / low material
  python3 -m autopilot.alerts comments   # comments.yml: new Meta comments to look at
  python3 -m autopilot.alerts overdue    # watchdog.yml: a queued post is 45+ min past its slot
  python3 -m autopilot.alerts tokens     # watchdog.yml (weekly): Meta/YouTube logins still work?

Each check keeps one issue per label. Overdue posts, failed runs and dead logins open the issue or
comment on it, which emails Milos at once, and close it when fine again. Runway and comments only
edit their issue's text and reach him in the daily summary (digest.py). Comments are only listed, never
liked, answered or hidden here (rules in comments.py). Without GITHUB_REPOSITORY
(e.g. locally) it prints the issue text instead.
"""
import json
import os
import subprocess
import sys
import time

from . import digest, store


def gh_api(path, method="GET", **fields):
    args = ["gh", "api", "-X", method, path]
    for k, v in fields.items():
        if isinstance(v, list):
            args += sum([["-f", f"{k}[]={x}"] for x in v], [])
        else:
            args += ["-f", f"{k}={v}"]
    for wait in (5, 20, 60, None):   # 2026-12-22: one GitHub 503 failed a stats and a runway run
        r = subprocess.run(args, capture_output=True, text=True, check=False)
        # POST only on 503 (GitHub did not take it): a retry after 500/502/504 could open an issue twice
        busy = ("HTTP 503",) if method == "POST" else ("HTTP 500", "HTTP 502", "HTTP 503", "HTTP 504")
        if not r.returncode or wait is None or not any(b in r.stderr for b in busy):
            break
        time.sleep(wait)
    if r.returncode:
        raise SystemExit(f"gh api {method} {path} failed: {r.stderr.strip()}")
    return json.loads(r.stdout or "null")


def report(label, title, body, open_it):
    """Open/comment (open_it) or close the single open issue with this label. Labels in digest.QUIET
    only get their issue text edited, which emails nobody; the daily summary picks it up."""
    slug = os.environ.get("GITHUB_REPOSITORY")
    if not slug:
        print(f"[{label}] {'OPEN' if open_it else 'ok'}: {title}\n{body}")
        return {"label": label, "open": open_it, "dry": True}
    if label in digest.QUIET:
        return quiet(slug, label, title, body, open_it)
    found = gh_api(f"repos/{slug}/issues?labels={label}&state=open&per_page=1")
    issue = found[0]["number"] if found else None
    if open_it and issue:
        # title first: the comment's email uses the issue title as its subject
        gh_api(f"repos/{slug}/issues/{issue}", "PATCH", title=title)
        gh_api(f"repos/{slug}/issues/{issue}/comments", "POST", body=body)
    elif open_it:
        issue = gh_api(f"repos/{slug}/issues", "POST", title=title, body=body,
                       labels=[label], assignees=[os.environ.get("ALERT_ASSIGNEE", "mordoss88")])["number"]
    elif issue:
        gh_api(f"repos/{slug}/issues/{issue}/comments", "POST", body="All good again, closing.")
        gh_api(f"repos/{slug}/issues/{issue}", "PATCH", state="closed")
    return {"label": label, "open": open_it, "issue": issue}


def quiet(slug, label, title, body, open_it):
    """Write the alert into its issue's text. Never comments, closes or assigns: those send emails."""
    found = gh_api(f"repos/{slug}/issues?labels={label}&state=all&per_page=1")   # also if Milos closed it
    issue = found[0]["number"] if found else None
    if open_it and issue:
        gh_api(f"repos/{slug}/issues/{issue}", "PATCH", title=title, body=digest.add(found[0].get("body"), body))
    elif open_it:
        issue = gh_api(f"repos/{slug}/issues", "POST", title=title, body=digest.add("", body), labels=[label])["number"]
    elif issue:
        gh_api(f"repos/{slug}/issues/{issue}", "PATCH", title=f"All good ({label})")
    return {"label": label, "open": open_it, "issue": issue, "email": "daily summary"}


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
    try:  # Milos 2026-12-17: 70:30 proven formats and a gap between posts on one account
        from . import mix
        lines += mix.alert_lines(mix.report())
    except Exception as e:  # noqa: BLE001 - never lose the runway alert over the mix check
        lines.append(f"- mix check error: {e}")
    today = r["today"]
    body = f"Runway check {today} (Belgrade):\n\n" + "\n".join(lines) if lines else ""
    return report("alert-runway", f"Runway low ({today})", body, bool(lines)), r


def comments():
    from . import comments as C
    res = C.new()
    rows = res["new"]
    if not rows:
        return {"label": "alert-comments", "new": 0}, res
    lines = [f"{len(rows)} new comment(s) {store.now_local():%Y-%m-%d %H:%M}. Rules: like genuine ones, reply only "
             "to factual questions, never political ones, hide only with Milos's OK.", ""]
    for r in sorted(rows, key=lambda r: r.get("time") or "")[:60]:
        text = (r["text"] or "").replace("\n", " ")[:200]
        post = " ".join((r["post"] or "").split())[:50].strip()   # one line per comment, digest.py reads lines
        lines.append(f"- {r['page']} {r['platform']} `{r['id']}` on _{post}_: {text}")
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


def post_ok():
    """A live post run finished clean: close the posting-problem issue so an open one means something."""
    return report("alert-post", "Posting problem: a post run failed", "", False)


OVERDUE_MIN = 45


def overdue_rows(now=None):
    """Queued Actions videos whose slot passed more than OVERDUE_MIN minutes ago and that still miss
    Instagram, Facebook or YouTube. TikTok is left out: inbox uploads have their own issue."""
    from datetime import timedelta
    from . import cli
    now = now or store.now_local()
    rows = []
    for v in store.tracker()["videos"]:
        slot = store.parse_slot(v.get("scheduled"))
        if not v.get("autopilot") or v.get("runner") != "actions" or not slot:
            continue
        if v.get("status") in ("posted", "dropped", "hold", "on-hold"):
            continue
        if not (now - timedelta(days=3) < slot < now - timedelta(minutes=OVERDUE_MIN)):
            continue
        try:
            _, ch = store.channel_for_profile(v["profile"])
        except SystemExit:
            rows.append({"video": v["id"], "slot": v["scheduled"], "missing": ["no channel for profile " + str(v.get("profile"))]})
            continue
        if ch.get("manual"):
            continue
        pub = v.get("publish", {})
        allowed = v.get("autopilot_platforms") or ch.get("platforms", [])
        missing = [p for p in allowed if p != "tiktok" and pub.get(p, {}).get("status") not in cli.SETTLED]
        if missing:
            rows.append({"video": v["id"], "slot": v["scheduled"], "missing": missing})
    return rows


def overdue():
    """Watchdog (2026-12-15 audit): the failure alert only fires when a run fails. If no run starts at
    all (Netlify tick or its GitHub token dead, Actions minutes used up), nothing said so."""
    rows = overdue_rows()
    lines = [f"- **{r['video']}** slot {r['slot']}: still missing {', '.join(r['missing'])}" for r in rows]
    body = (f"Overdue posts ({store.now_local():%Y-%m-%d %H:%M} Belgrade): the slot passed more than {OVERDUE_MIN} "
            "minutes ago.\n\n" + "\n".join(lines) + "\n\nCheck that post runs are starting (Actions tab), the Netlify "
            "function post-tick and its GITHUB_DISPATCH_TOKEN, and the Actions minutes under Billing.") if rows else ""
    return report("alert-overdue", f"Overdue posts ({len(rows)})", body, bool(rows))


def token_rows():
    """One row per saved login: does the platform still accept it? TikTok is not called (a refresh can
    rotate its token, and Actions keeps those in their own secret)."""
    import requests
    from .publishers import meta, youtube
    rows = []
    for key, a in sorted(store.secrets().get("accounts", {}).items()):
        kind, _, name = key.partition(":")
        try:
            if kind == "meta":
                r = requests.get(f"{meta.GRAPH}/{a['page_id']}", params={"access_token": a["page_token"], "fields": "name"},
                                 timeout=60).json()
                ok, note = "name" in r, r.get("name") or str(r.get("error", {}).get("message", r))[:120]
            elif kind == "youtube":
                tok, who = youtube._access_token(name)
                ok, note = bool(tok), who or ""
            else:
                continue
        except BaseException as e:  # noqa: BLE001  one dead login must not hide the others
            ok, note = False, f"{type(e).__name__}: {e}"[:160]
        rows.append({"login": key, "ok": ok, "note": note})
    return rows


def tokens():
    rows = token_rows()
    bad = [r for r in rows if not r["ok"]]
    body = ("Login check " + f"{store.now_local():%Y-%m-%d %H:%M}" + ": these logins no longer work. Log in again "
            "(README, Logins) and update the TOKENS_JSON secret.\n\n"
            + "\n".join(f"- **{r['login']}**: {r['note']}" for r in bad)) if bad else ""
    return {**report("alert-tokens", f"Logins not working ({len(bad)})", body, bool(bad)), "checked": len(rows)}


def main(argv=None):
    which = (argv or sys.argv[1:] or [""])[0]
    if which == "runway":
        out, _ = runway()
    elif which == "comments":
        out, _ = comments()
    elif which == "post-failed":
        out = post_failed()
    elif which == "post-ok":
        out = post_ok()
    elif which == "overdue":
        out = overdue()
    elif which == "tokens":
        out = tokens()
    else:
        raise SystemExit("usage: python3 -m autopilot.alerts runway|comments|post-failed|post-ok|overdue|tokens")
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
