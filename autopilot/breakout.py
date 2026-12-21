"""Breakout alerts: tell Milos when a fresh video does clearly better than that channel usually does.

Runs inside publish_stats (twice an hour, no Claude). For every live post up to 7 days old it
compares views with the channel's own recent posts on the same platform:

  * same age  - what the last 20 posts had at the same age (from history.json, built up run by run);
                needs 5 such posts, so it gets sharper after about a week of runs.
  * lifetime  - fallback while history is thin: the median *total* views of those posts. They are
                older, so this is a cautious bar and a hit on it is a real outlier.

Levels (each alerted once per post, again when it climbs): breakout = 2x usual at the same age
(1.5x the lifetime median), viral = 5x. "loved" = likes+comments+shares per view at 2x the usual
rate with at least half the usual views: a format people like even before reach catches up.

history.json is deployed next to stats.json on the Netlify site and fetched back at the start of the
next run, so no repo commits are needed. Alerts go to the single open GitHub issue labelled
alert-breakout (alerts.report), which notifies Milos through the GitHub app.
Tunable by env: BREAKOUT_X, BREAKOUT_VIRAL_X, BREAKOUT_MIN_VIEWS.
"""
import os
import statistics
from datetime import datetime, timezone

import requests

from . import store

SITE = os.environ.get("STATS_SITE_URL", "https://autopilot-istorija.netlify.app")
X = float(os.environ.get("BREAKOUT_X", 2))
VIRAL_X = float(os.environ.get("BREAKOUT_VIRAL_X", 5))
LIFETIME_X = 1.5
LOVED_X = 2.0
MIN_VIEWS = int(os.environ.get("BREAKOUT_MIN_VIEWS", 100))
MAX_AGE_H = 7 * 24
KEEP_H = 30 * 24
PEERS, MIN_PEERS = 20, 5
RANK = {"breakout": 1, "viral": 2}
PL = {"facebook": "Facebook", "instagram": "Instagram", "youtube": "YouTube", "tiktok": "TikTok"}
NAMES = {"istorija": "Istorija bez filtera", "lovelies": "Kiki Tells", "poljoprivreda": "Zanimljiva poljoprivreda"}


def fold(data):
    """Last run's history/stats with folded channels (channels.json "shown_as", e.g. kombend's TikTok
    inside poljoprivreda since 2026-12-21) moved under the channel they show as, so baselines,
    Growth lines and held numbers carry on instead of starting over."""
    if not isinstance(data, dict):
        return data
    if isinstance(data.get("videos"), dict):
        vids = {}
        for k, pts in data["videos"].items():
            vids.setdefault(store.fold_key(k), pts)
        data["videos"] = vids
    if isinstance(data.get("daily"), dict):
        data["daily"] = {d: store.fold_shown(v) for d, v in data["daily"].items()}
    for k in ("channels", "followers", "avatars"):
        if isinstance(data.get(k), dict):
            data[k] = store.fold_shown(data[k])
    return data


def _t(v):
    if not v:
        return None
    s = str(v).replace("Z", "+00:00")
    if len(s) > 5 and s[-5] in "+-" and s[-3] != ":":   # Graph's +0000
        s = s[:-2] + ":" + s[-2:]
    try:
        t = datetime.fromisoformat(s)
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def fetch_history(path):
    """Last run's history.json from the live site; empty on 404 or any error (logged in notes)."""
    try:
        r = requests.get(f"{SITE}/{path}/history.json", timeout=20, headers={"Cache-Control": "no-cache"})
        if r.status_code == 404:
            return {}, None
        r.raise_for_status()
        return fold(r.json()), None
    except Exception as e:  # noqa: BLE001 - never break the dashboard for this
        return {}, f"breakout history: {e}"


def fetch_stats(path):
    """Last run's stats.json from the live site; None on any error."""
    try:
        r = requests.get(f"{SITE}/{path}/stats.json", timeout=20, headers={"Cache-Control": "no-cache"})
        r.raise_for_status()
        return fold(r.json())
    except Exception:  # noqa: BLE001 - never break the dashboard for this
        return None


HELD = ("views", "likes", "comments", "shares", "reach")


def hold_last_good(out, hist, prev):
    """Counts never go down, so a lower number means the API glitched (Meta's insights
    sometimes answer 0 or an error for hours). Keep the best number seen before for that post,
    from the last stats.json and from history.json, and mark the row stale. Returns how many rows."""
    vids = (hist or {}).get("videos", {})
    old = {}
    for c, plats in ((prev or {}).get("channels") or {}).items():
        for p, rows in plats.items():
            for r in rows:
                old[f"{c}|{p}|{r.get('id')}"] = r
    held = 0
    # A whole platform missing this run (its API call failed, e.g. Meta down for a run) would drop all its
    # views from the totals ("my views went millions down", 2026-12-21). Keep last run's rows, marked stale.
    # Only when this run tried that platform and got an error, so a platform removed on purpose stays gone.
    out["missing"] = []
    for c, plats in ((prev or {}).get("channels") or {}).items():
        for p, rows in plats.items():
            if p not in out["channels"].get(c, {}) and rows and _expected(out, c, p):
                out["channels"].setdefault(c, {})[p] = [{**r, "stale": True} for r in rows]
                out["missing"].append(f"{c} {p}")
    for c, plats in out["channels"].items():
        for p, rows in plats.items():
            for r in rows:
                key = f"{c}|{p}|{r.get('id')}"
                best = dict(old.get(key) or {})
                pts = vids.get(key)
                if pts:
                    best["views"] = max(best.get("views") or 0, max(v for _, v in pts))
                hit = False
                for k in HELD:
                    b = best.get(k)
                    if isinstance(b, (int, float)) and (r.get(k) is None or r[k] < b):
                        if r.get(k) is not None or k == "views":
                            r[k] = b
                            hit = True
                if hit:
                    r["stale"] = True
                    held += 1
    return held


def _expected(out, c, p):
    """True when this run tried platform p for channel c and got an error (a note "<c> <p>: <error>";
    the note's channel may be one shown inside c, e.g. kombend inside poljoprivreda)."""
    for n in out.get("notes") or []:
        who, sep, rest = str(n).partition(" ")
        if sep and store.shown_as(who) == c and rest.startswith(p + ":") and rest != p + ": no login":
            return True
    return False


def _live(r, now):
    if r.get("publish_at") and (_t(r["publish_at"]) or now) > now:
        return False
    if r.get("privacy") and r["privacy"] != "public":
        return False
    return r.get("views") is not None and _t(r.get("at")) is not None


def _eng(r):
    v = r.get("views") or 0
    return sum(r.get(k) or 0 for k in ("likes", "comments", "shares")) / v if v else None


def update_history(hist, out, now):
    """Add this run's views as a point [age_h, views] per post: hourly for 2 days, then every 6 h."""
    vids = hist.setdefault("videos", {})
    for c, plats in out["channels"].items():
        for p, rows in plats.items():
            for r in rows:
                if not _live(r, now):
                    continue
                age = (now - _t(r["at"])).total_seconds() / 3600
                if age > KEEP_H or age < 0:
                    continue
                pts = vids.setdefault(f"{c}|{p}|{r['id']}", [])
                gap = 1 if age < 48 else 6
                if not pts or age - pts[-1][0] >= gap * 0.9:
                    pts.append([round(age, 2), r["views"]])
                else:
                    pts[-1][1] = max(pts[-1][1], r["views"])   # keep the newest count in the current slot
    for k in [k for k, pts in vids.items() if pts and pts[-1][0] > KEEP_H]:
        del vids[k]
    return hist


DAILY_KEEP = 800   # days of channel totals kept for the Growth charts


def update_daily(hist, out, now, prev_daily=None):
    """One point per Belgrade day per channel+platform: [followers, views, likes, comments] summed over
    live posts, overwritten each run so the day ends on its last numbers. Feeds the Growth charts.
    prev_daily (last stats.json's copy) restores the series if history.json couldn't be read."""
    from zoneinfo import ZoneInfo
    daily = hist.setdefault("daily", {})
    for d, v in (prev_daily or {}).items():
        daily.setdefault(d, v)
    today = now.astimezone(ZoneInfo("Europe/Belgrade")).strftime("%Y-%m-%d")
    fol = out.get("followers") or {}
    snap = {}
    for c in set(out["channels"]) | set(fol):
        for p in set((out["channels"].get(c) or {})) | set(fol.get(c) or {}):
            rows = [r for r in (out["channels"].get(c) or {}).get(p) or [] if _live(r, now)]
            f = (fol.get(c) or {}).get(p)
            if not rows and f is None:
                continue
            snap.setdefault(c, {})[p] = [f] + [sum(r.get(k) or 0 for r in rows) for k in ("views", "likes", "comments")]
    if snap:
        daily[today] = snap
    for d in sorted(daily)[:-DAILY_KEEP]:
        del daily[d]
    out["daily"] = daily
    return daily


def views_at(pts, age):
    """Views at `age` hours, linearly between two history points; None when history doesn't span it."""
    if not pts:
        return None
    for (a0, v0), (a1, v1) in zip(pts, pts[1:]):
        if a0 <= age <= a1:
            return v0 + (v1 - v0) * ((age - a0) / (a1 - a0) if a1 > a0 else 1)
    a, v = pts[0] if age < pts[0][0] else pts[-1]
    return v if abs(a - age) <= max(0.5, age * 0.1) else None


def check(out, hist, now=None):
    """Annotate hot rows with r["hot"] and return the posts worth an alert this run."""
    now = now or datetime.now(timezone.utc)
    vids = (hist or {}).get("videos", {})
    alerted = (hist or {}).setdefault("alerted", {})
    found = []
    for c, plats in out["channels"].items():
        for p, rows in plats.items():
            live = sorted((r for r in rows if _live(r, now)), key=lambda r: _t(r["at"]), reverse=True)
            for i, r in enumerate(live):
                age = (now - _t(r["at"])).total_seconds() / 3600
                if age < 1 or age > MAX_AGE_H:
                    continue
                peers = live[i + 1:i + 1 + PEERS]
                if len(peers) < MIN_PEERS:
                    continue
                same = [x for x in (views_at(vids.get(f"{c}|{p}|{q['id']}"), age) for q in peers) if x is not None]
                if len(same) >= MIN_PEERS:
                    usual, basis, bar = statistics.median(same), "same age", X
                else:
                    usual, basis, bar = statistics.median(q["views"] for q in peers), "lifetime", LIFETIME_X
                ratio = r["views"] / max(usual, 1)
                level = None
                if r["views"] >= MIN_VIEWS:
                    level = "viral" if ratio >= VIRAL_X else "breakout" if ratio >= bar else None
                rates = [e for e in map(_eng, peers) if e is not None]
                loved = (r["views"] >= max(MIN_VIEWS, usual / 2) and rates and (_eng(r) or 0) > 0
                         and _eng(r) >= LOVED_X * max(statistics.median(rates), 1e-9))
                if not level and not loved:
                    continue
                r["hot"] = {"level": level or "loved", "x": round(ratio, 1)}
                key = f"{c}|{p}|{r['id']}"
                hit = {"channel": c, "platform": p, "id": r["id"], "url": r.get("url"),
                       "title": (r.get("title") or r.get("caption") or "").split("\n")[0][:80],
                       "views": r["views"], "age_h": age, "usual": round(usual), "basis": basis,
                       "x": round(ratio, 1), "level": level, "loved": bool(loved),
                       "eng": _eng(r), "usual_eng": statistics.median(rates) if rates else None}
                prev = alerted.get(key, {})
                new_level = level and RANK[level] > RANK.get(prev.get("level"), 0)
                new_loved = loved and not prev.get("loved")
                if new_level or new_loved:
                    found.append(hit)
                    alerted[key] = {"level": level if new_level else prev.get("level"),
                                    "loved": bool(prev.get("loved") or loved), "at": now.isoformat(timespec="minutes")}
    for k in [k for k in alerted if k not in vids]:   # older than 30 days or gone
        del alerted[k]
    return found


def _age(h):
    return f"{h:.0f} h" if h < 48 else f"{h / 24:.1f} days"


def text(found):
    lines = []
    for f in sorted(found, key=lambda f: -f["x"]):
        icon = {"viral": "🚀", "breakout": "🔥"}.get(f["level"], "💜")
        title = f"[{f['title'] or '(no caption)'}]({f['url']})" if f.get("url") else f"_{f['title']}_"
        what = []
        if f["level"]:
            what.append(f"**{f['x']}x** usual: {f['views']:,} views in {_age(f['age_h'])} "
                        f"(usual {f['usual']:,} {'at that age' if f['basis'] == 'same age' else 'lifetime'})")
        if f["loved"]:
            what.append(f"engagement {f['eng']:.1%} vs usual {f['usual_eng']:.1%}")
        lines.append(f"- {icon} **{NAMES.get(f['channel'], f['channel'])}** {PL.get(f['platform'], f['platform'])}: "
                     f"{title}. " + "; ".join(what))
    return lines


def alert(found):
    from . import alerts
    if not found:
        return None
    top = max(found, key=lambda f: f["x"])
    body = (f"{store.now_local():%Y-%m-%d %H:%M} (Belgrade). Doing better than usual right now:\n\n"
            + "\n".join(text(found))
            + "\n\n🚀 viral (5x) · 🔥 breakout (2x) · 💜 loved (high likes/comments per view). "
              "Worth a follow-up in the same format, a pinned comment, or replying to comments while it's hot.")
    return alerts.report("alert-breakout", f"Breakout: {top['title'][:50]} ({top['x']}x)", body, True)
