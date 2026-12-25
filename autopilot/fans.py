"""Top fans for the dashboard tab "Top fans" (2026-12-25, Milos asked): who comments most, who subscribed.

What the official APIs allow (checked 2026-12-25):
- commenters: Instagram usernames and YouTube handles. Facebook only when the page login returns "from"
  (today it mostly doesn't); comments without a name are only counted. TikTok has no comments API.
- followers: only YouTube, and only people whose subscriptions are public (subscriptions.list
  myRecentSubscribers). Facebook, Instagram and TikTok give a number, never a list.
- likers: nobody. No platform hands out who liked a post.

top_comments.build reads the comments anyway and passes every post it reads to `cache`, so this costs no
extra calls after the first run. The cache holds every commenter's name, so it lives in the site's private
blob store (Netlify Blobs "live", key "fans"), never in git or stats.json. stats.json gets only the lists:

out["fans"] = {"people": {days: [{c, p, by, url, n, likes, at}]}, "nameless": {channel: count},
               "subs": [{c, by, url, at}]}          days = "1", "7", "30", "90", "0" (all time)
cache = {"<channel>|<platform>|<post id>": {person: [name, url, [[time, likes], ...]]}}, "" = no name given
"""
import json
import os
from datetime import datetime, timedelta, timezone

import requests

from . import store

KEY = "fans"
YT = "https://www.googleapis.com/youtube/v3/"
WINDOWS = (1, 7, 30, 90, 0)
TOP, MIN_COMMENTS, SUBS = 25, 2, 50   # per channel + platform; a single comment doesn't make a fan


def _blob_url(method):
    from .live_keys import STORE
    r = method(f"https://api.netlify.com/api/v1/blobs/{os.environ['NETLIFY_SITE_ID']}/{STORE}/{KEY}", timeout=30,
               headers={"Authorization": "Bearer " + os.environ["NETLIFY_AUTH_TOKEN"],
                        "Accept": "application/json;type=signed-url"})
    if r.status_code == 404:
        return None
    r.raise_for_status()
    return r.json()["url"]


def load():
    """The private cache; {} when there is none yet. Raises when it can't be read (then it must not be replaced)."""
    url = _blob_url(requests.get)
    r = requests.get(url, timeout=30) if url else None
    if r is None or r.status_code == 404:
        return {}
    r.raise_for_status()
    return r.json()


def save(cache):
    url = _blob_url(requests.put)
    if not url:
        raise RuntimeError("blob store not found")
    requests.put(url, data=json.dumps(cache, ensure_ascii=False).encode(), timeout=30,
                 headers={"Cache-Control": "max-age=0, stale-while-revalidate=60"}).raise_for_status()


def tally(comments):
    """One post's comments (top_comments readers) -> its cache entry."""
    out = {}
    for x in comments:
        who = str(x.get("uid") or x.get("by") or "") if x.get("by") else ""
        row = out.setdefault(who, [x.get("by") or "", x.get("url") or "", []])
        row[2].append([x.get("at"), x.get("likes") or 0])
    return out


def own_ids():
    """Ids and lower-case names of Milos's own pages and channels: one commenting on another is not a fan."""
    out = set()
    for a in (store.secrets().get("accounts") or {}).values():
        out |= {a.get("page_id"), a.get("ig_username"), a.get("page_name")}
    for c in store.channels().values():
        m, y = c.get("meta") or {}, c.get("youtube") or {}
        out |= {m.get("page_id"), m.get("page_name"), *(m.get("page_aliases") or []), y.get("channel_id"), y.get("handle")}
    return {str(x).lower() for x in out if x}


def people(cache, now=None, own=None):
    """({days: ranked commenters}, {channel: comments without a name}). own: see own_ids()."""
    from .top_comments import _when
    own = own_ids() if own is None else own
    now = now or datetime.now(timezone.utc)
    lists, nameless = {}, {}
    for days in WINDOWS:
        since, got = now - timedelta(days=days) if days else None, {}
        for key, persons in cache.items():
            c, p, _ = key.split("|", 2)
            for who, (name, url, marks) in persons.items():
                if not who:
                    if not days:
                        nameless[c] = nameless.get(c, 0) + len(marks)
                    continue
                if who.lower() in own or name.lower() in own:
                    continue
                for at, likes in marks:
                    if since and (_when(at) or since) <= since:
                        continue
                    f = got.setdefault((c, p, who), {"c": c, "p": p, "by": name, "url": url, "n": 0, "likes": 0, "at": ""})
                    f["n"] += 1
                    f["likes"] += likes
                    f["at"] = max(f["at"], at or "")
        ranked, count, kept = sorted(got.values(), key=lambda f: (-f["n"], -f["likes"], f["by"])), {}, []
        for f in ranked:
            k = (f["c"], f["p"])
            if f["n"] >= MIN_COMMENTS and count.get(k, 0) < TOP:
                count[k] = count.get(k, 0) + 1
                kept.append(f)
        lists[str(days)] = kept
    return lists, nameless


def yt_subscribers(token):
    r = requests.get(YT + "subscriptions", params={"part": "snippet,subscriberSnippet", "myRecentSubscribers": "true",
                                                   "maxResults": SUBS},
                     headers={"Authorization": f"Bearer {token}"}, timeout=30).json()
    if "error" in r:
        raise RuntimeError((r["error"].get("message") or "youtube error")[:160])
    out = []
    for x in r.get("items", []):
        s = x.get("subscriberSnippet") or {}
        if s.get("title"):
            out.append({"by": s["title"], "at": (x.get("snippet") or {}).get("publishedAt"),
                        "url": f"https://www.youtube.com/channel/{s['channelId']}" if s.get("channelId") else ""})
    return out


def subscribers(prev=None, notes=None):
    """Newest public YouTube subscribers of every channel with a YouTube login; last run's list on an error."""
    from .publishers import youtube
    out = []
    for name in store.channels():
        if not store.account(f"youtube:{name}"):
            continue
        c = store.shown_as(name)
        try:
            out += [dict(s, c=c) for s in yt_subscribers(youtube._access_token(name)[0])]
        except Exception as e:  # noqa: BLE001
            out += [s for s in prev or [] if s.get("c") == c]
            if notes is not None:
                notes.append(f"{name} youtube subscribers: {e}")
    own = own_ids()
    out = [s for s in out if s["by"].lower() not in own and (s.get("url") or "").rsplit("/", 1)[-1].lower() not in own]
    return sorted(out, key=lambda s: s.get("at") or "", reverse=True)
