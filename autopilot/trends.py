"""Trend finder: breakout videos in our niches, without Claude.

  python3 -m autopilot.trends            # scan, print the report
  python3 -m autopilot.trends --report   # also open/comment the GitHub issue labelled "trends"
  python3 -m autopilot.trends --all      # include videos already reported earlier

Three sources, all from the YouTube Data API (config in trends.json):
  1. queries  - search each phrase for videos of the last `days`, sorted by views. A video is a
                BREAKOUT when it has many views for the size or age of its channel: that is how a
                new format shows up before everyone copies it.
  2. watch    - competitor channels: their uploads of the last `days` with views per day.
  3. charts   - YouTube's own "most popular" list per country (what the region watches right now).

Quota: one search costs 100 units of the 10,000/day the Google project has (an upload costs
1,600), so keep `queries` short. Everything else costs 1 unit per call.

State: data/state/trends_seen.json keeps the video ids already reported, so each run lists only
what is new. TikTok and Instagram have no search API, so they are not covered here.
"""
import datetime as dt
import html
import re
import sys
from pathlib import Path

import requests

from . import store
from .publishers import youtube as yt

API = "https://www.googleapis.com/youtube/v3/"
HERE = Path(__file__).resolve().parent.parent
CONFIG = HERE / "trends.json"
STATE = HERE / "data" / "state" / "trends_seen.json"
KEEP_DAYS = 45  # forget reported ids after this long


def _now():
    return dt.datetime.now(dt.timezone.utc)


def _when(text):
    return dt.datetime.fromisoformat(text.replace("Z", "+00:00"))


def _n(x):
    x = int(x or 0)
    if x >= 1_000_000:
        return f"{x / 1_000_000:.1f}M"
    if x >= 1_000:
        return f"{x / 1_000:.0f}K" if x >= 10_000 else f"{x / 1_000:.1f}K"
    return str(x)


class Client:
    """Thin YouTube Data API reader that counts quota units."""

    def __init__(self, token):
        self.h = {"Authorization": "Bearer " + token}
        self.units = 0

    def get(self, path, cost=1, **params):
        self.units += cost
        r = requests.get(API + path, params=params, headers=self.h, timeout=30).json()
        if "error" in r:
            raise RuntimeError(f"YouTube {path}: {r['error'].get('message')}")
        return r

    def videos(self, ids):
        out = {}
        ids = list(dict.fromkeys(ids))
        for i in range(0, len(ids), 50):
            r = self.get("videos", part="snippet,statistics,contentDetails", id=",".join(ids[i:i + 50]))
            for it in r.get("items", []):
                out[it["id"]] = it
        return out

    def channels(self, ids):
        out = {}
        ids = list(dict.fromkeys(ids))
        for i in range(0, len(ids), 50):
            r = self.get("channels", part="snippet,statistics,contentDetails", id=",".join(ids[i:i + 50]))
            for it in r.get("items", []):
                out[it["id"]] = it
        return out


def row(video, channel, now=None):
    """One flat record for a video + its channel."""
    now = now or _now()
    sn, st = video["snippet"], video.get("statistics", {})
    cst = (channel or {}).get("statistics", {})
    age_h = max((now - _when(sn["publishedAt"])).total_seconds() / 3600, 1)
    views = int(st.get("viewCount") or 0)
    subs = int(cst.get("subscriberCount") or 0)
    born = (channel or {}).get("snippet", {}).get("publishedAt")
    return {
        "id": video["id"], "title": html.unescape(sn["title"]), "channel": sn["channelTitle"].strip(), "channel_id": sn["channelId"],
        "published": sn["publishedAt"], "age_days": round(age_h / 24, 1), "views": views,
        "views_per_day": int(views / (age_h / 24)) if age_h >= 24 else views,
        "likes": int(st.get("likeCount") or 0), "comments": int(st.get("commentCount") or 0),
        "subs": subs, "channel_age_days": (now - _when(born)).days if born else None,
        "duration": video.get("contentDetails", {}).get("duration", ""),
        "lang": sn.get("defaultAudioLanguage") or sn.get("defaultLanguage") or "",
        "url": "https://youtu.be/" + video["id"],
    }


EXYU_LANGS = {"sr", "hr", "bs", "sh", "sl", "mk", "sr-latn", "sr-cyrl"}
EXYU_MARKS = re.compile(
    r"[čćžšđ]|[\u0400-\u04ff]|\b(kako|zašto|zasto|koji|najbolj\w*|polovn\w*|cena|cijena|srbij\w*|hrvat\w*|bosn\w*|"
    r"selo|sela|njiv\w*|oranje|imt|rakovica|zetor|torpedo|vinkovi\w*|poljoprivred\w*|istorij\w*|povijest\w*|"
    r"domaćin\w*|kralj\w*|traktori|traktorom|traktora)\b", re.I)
NON_LATIN = re.compile(r"[\u0370-\u03ff\u0400-\u04ff\u0590-\u06ff\u0900-\u0dff\u0e00-\u0eff\u3040-\u9fff\uac00-\ud7af]")


def lang_ok(r, want):
    """Soft language filter, because YouTube's relevanceLanguage is only a hint.
    want "exyu": Serbian/Croatian/Bosnian audio tag, or a title that looks South Slavic.
    want "en": English audio tag, or no tag and a Latin-script title."""
    if not want:
        return True
    tag = (r.get("lang") or "").lower()
    text = f"{r['title']} {r['channel']}"
    if want == "exyu":
        if tag:
            return tag in EXYU_LANGS or tag.split("-")[0] in EXYU_LANGS
        return bool(EXYU_MARKS.search(text))
    if want == "en":
        if NON_LATIN.search(text):
            return False
        return tag.startswith("en") if tag else True
    return True


def breakout(r, rules):
    """Why this video stands out, or None. Rules: min_views, small_subs, ratio, new_channel_days."""
    if r["views"] < rules.get("min_views", 50_000):
        return None
    why = []
    if r["channel_age_days"] is not None and r["channel_age_days"] <= rules.get("new_channel_days", 90):
        why.append(f"channel only {r['channel_age_days']} days old")
    if r["subs"] <= rules.get("small_subs", 20_000):
        why.append(f"small channel ({_n(r['subs'])} subs)")
    elif r["subs"] and r["views"] / r["subs"] >= rules.get("ratio", 3):
        why.append(f"{r['views'] / r['subs']:.0f}x its subscribers")
    return ", ".join(why) or None


def scan(conf, client, now=None):
    now = now or _now()
    days = conf.get("days", 7)
    after = (now - dt.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    rules = conf.get("rules", {})
    out = {"at": now.isoformat(timespec="minutes"), "days": days, "groups": {}, "watch": [], "charts": {}, "errors": []}

    # 1. searches
    found = {}  # video id -> group
    for q in conf.get("queries", []):
        params = dict(part="id", q=q["q"], type="video", order="viewCount", maxResults=25, publishedAfter=after)
        for k in ("regionCode", "relevanceLanguage", "videoDuration"):
            if q.get(k):
                params[k] = q[k]
        try:
            r = client.get("search", cost=100, **params)
        except RuntimeError as e:
            out["errors"].append(f"{q['q']}: {e}")
            continue
        for it in r.get("items", []):
            found.setdefault(it["id"]["videoId"], (q.get("group", "other"), q["q"], q.get("lang")))
    vids = client.videos(found)
    chans = client.channels([v["snippet"]["channelId"] for v in vids.values()])
    skip = {c.lower() for c in conf.get("skip_channels", [])}
    for vid, v in vids.items():
        r = row(v, chans.get(v["snippet"]["channelId"]), now)
        if r["channel"].lower() in skip or not lang_ok(r, found[vid][2]):
            continue
        r["why"] = breakout(r, {**rules, **conf.get("rules_by_group", {}).get(found[vid][0], {})})
        if not r["why"]:
            continue
        r["query"] = found[vid][1]
        out["groups"].setdefault(found[vid][0], []).append(r)
    for g in out["groups"].values():
        g.sort(key=lambda r: -r["views_per_day"])

    # 2. competitor watch
    watch = conf.get("watch", [])
    wch = client.channels([w["id"] for w in watch]) if watch else {}
    for w in watch:
        c = wch.get(w["id"])
        if not c:
            out["errors"].append(f"watch {w.get('name', w['id'])}: channel not found")
            continue
        try:
            pl = client.get("playlistItems", part="contentDetails", maxResults=15,
                            playlistId=c["contentDetails"]["relatedPlaylists"]["uploads"])
        except RuntimeError as e:
            out["errors"].append(f"watch {w.get('name')}: {e}")
            continue
        recent = client.videos([i["contentDetails"]["videoId"] for i in pl.get("items", [])])
        rows = [row(v, c, now) for v in recent.values()]
        rows = sorted([r for r in rows if r["age_days"] <= days], key=lambda r: -r["views"])
        st = c["statistics"]
        out["watch"].append({"name": c["snippet"]["title"], "id": w["id"], "subs": int(st.get("subscriberCount") or 0),
                             "views": int(st.get("viewCount") or 0), "videos": int(st.get("videoCount") or 0),
                             "recent": rows[:5]})

    # 3. regional charts
    for region in conf.get("charts", []):
        try:
            r = client.get("videos", part="snippet,statistics,contentDetails", chart="mostPopular",
                           regionCode=region, maxResults=conf.get("chart_size", 10))
        except RuntimeError as e:
            out["errors"].append(f"chart {region}: {e}")
            continue
        out["charts"][region] = [row(v, None, now) for v in r.get("items", [])]
    out["quota_units"] = client.units
    return out


def mark_new(report, state, now=None):
    """Flag rows not reported before and remember them. Returns the number of new breakouts."""
    now = now or _now()
    seen = state.setdefault("seen", {})
    cutoff = (now - dt.timedelta(days=KEEP_DAYS)).isoformat()
    for k in [k for k, t in seen.items() if t < cutoff]:
        del seen[k]
    new = 0
    for rows in report["groups"].values():
        for r in rows:
            r["new"] = r["id"] not in seen
            if r["new"]:
                new += 1
                seen[r["id"]] = now.isoformat(timespec="minutes")
    prev = state.setdefault("watch", {})
    for w in report["watch"]:
        p = prev.get(w["id"])
        if p:
            w["subs_gain"], w["views_gain"], w["since"] = w["subs"] - p["subs"], w["views"] - p["views"], p["at"]
        prev[w["id"]] = {"subs": w["subs"], "views": w["views"], "at": now.strftime("%Y-%m-%d")}
    return new


def _line(r):
    return (f"- [{r['title'][:80]}]({r['url']}) | **{_n(r['views'])}** views in {r['age_days']} d "
            f"({_n(r['views_per_day'])}/day) | {r['channel']} | {r['why']}")


def text(report, only_new=True, top=6):
    lines = [f"Trend scan {report['at'][:16].replace('T', ' ')} UTC, videos of the last {report['days']} days."]
    any_rows = False
    for group, rows in report["groups"].items():
        rows = [r for r in rows if r.get("new", True) or not only_new][:top]
        if not rows:
            continue
        any_rows = True
        lines += ["", f"### Breakouts: {group}"] + [_line(r) for r in rows]
    if not any_rows:
        lines += ["", "No new breakout videos since the last scan."]
    if report["watch"]:
        lines += ["", "### Competitors"]
        for w in report["watch"]:
            gain = f", +{_n(w['views_gain'])} views and {w['subs_gain']:+d} subs since {w['since']}" if "views_gain" in w else ""
            lines.append(f"- **{w['name']}**: {_n(w['subs'])} subs, {_n(w['views'])} views{gain}")
            for r in w["recent"][:3]:
                lines.append(f"  - [{r['title'][:70]}]({r['url']}) {_n(r['views'])} in {r['age_days']} d")
    for region, rows in report["charts"].items():
        lines += ["", f"### Most popular on YouTube, {region}"]
        lines += [f"- [{r['title'][:70]}]({r['url']}) {_n(r['views'])} | {r['channel']}" for r in rows[:8]]
    if report["errors"]:
        lines += ["", "### Errors"] + [f"- {e}" for e in report["errors"]]
    lines += ["", f"_Quota used: {report.get('quota_units', 0)} of 10,000 units._"]
    return "\n".join(lines)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    conf = store.load_json(CONFIG, {})
    token = yt._access_token(conf.get("token_channel", "istorija"))[0]
    report = scan(conf, Client(token))
    state = store.load_json(STATE, {})
    new = mark_new(report, state)
    body = text(report, only_new="--all" not in argv)
    print(body)
    if "--no-save" not in argv:
        store.save_json(STATE, state)
        store.save_json(HERE / "data" / "trends.json", report)
    if "--report" in argv:
        from . import alerts
        slug_title = f"Trends: {new} new breakout video{'s' if new != 1 else ''} ({report['at'][:10]})"
        if new or report["errors"]:
            alerts.report("trends", slug_title, body, True)
    return report


if __name__ == "__main__":
    main()
