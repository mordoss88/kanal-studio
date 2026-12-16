"""due.json: the slots the Netlify ticks need (2026-12-15, growth plan "anything due?" check).

Before this, post-tick and early-tick started post.yml at every fixed slot time, whether or not a
video was queued, and their UTC crons broke every DST change. publish_stats writes this file next
to stats.json each hour; netlify/functions/post-run.js and post-early.js read it and start a run only
when a queued Actions video's slot is near (or overdue). When the file is missing or older than
3 h they fall back to the fixed Belgrade slots, computed in Belgrade time, so DST no longer matters.
"""
from datetime import timedelta, timezone

from . import cli, store

DONE = cli.DONE
BACK = timedelta(days=3)      # same window as alerts.overdue_rows
AHEAD = timedelta(days=14)


def slots(now=None):
    """[{id, at (UTC ISO), post: bool, tiktok: bool}] for queued Actions videos, oldest first.
    post = Instagram/Facebook/YouTube still to do; tiktok = an inbox upload still to send."""
    now = now or store.now_local()
    rows = []
    for v in store.tracker()["videos"]:
        slot = store.parse_slot(v.get("scheduled"))
        if not v.get("autopilot") or v.get("runner") != "actions" or not slot:
            continue
        if v.get("status") in ("posted", "dropped", "hold", "on-hold"):
            continue
        if not (now - BACK < slot < now + AHEAD):
            continue
        try:
            name, ch = store.channel_for_profile(v["profile"])
        except SystemExit:
            continue
        if ch.get("manual"):
            continue
        pub = v.get("publish", {})
        allowed = v.get("autopilot_platforms") or ch.get("platforms", [])
        post = any(p != "tiktok" and pub.get(p, {}).get("status") not in DONE for p in allowed)
        tiktok = ("tiktok" in ch.get("platforms", []) and v.get("tiktok_inbox") is not False
                  and (not v.get("autopilot_platforms") or "tiktok" in v["autopilot_platforms"])
                  and pub.get("tiktok", {}).get("status") not in DONE)
        if post or tiktok:
            rows.append({"id": v["id"], "at": slot.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                         "post": post, "tiktok": tiktok})
    return sorted(rows, key=lambda r: r["at"])


def build(now=None):
    now = now or store.now_local()
    return {"generated": now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "slots": slots(now)}
