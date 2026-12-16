"""Most liked comments for the dashboard tab "Top comments" (2026-12-16, Milos asked).

Reads comments (read-only) on the posts stats.pull already found, on Facebook, Instagram and YouTube.
TikTok has no comments API for creator accounts, so it is left out.

To save API calls and Actions minutes, a post's comments are read again only when its comment count
changed, when it is less than RECENT old and its last read is more than FRESH ago (likes still come in),
or when its last read is more than STALE ago. Otherwise the comments from the last run (the live
stats.json) are kept. Only comments with at least 1 like are kept, PER_POST per post, and never our own
comments or hidden ones.

out["top_comments"] = {"items": [{c, p, post, id, text, likes, at, by, reply}], "read": {key: [count, iso]}}
where key is "<channel>|<platform>|<post id>".
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import requests

from . import store

G = "https://graph.facebook.com/v27.0/"
YT = "https://www.googleapis.com/youtube/v3/"
PLATFORMS = ("facebook", "instagram", "youtube")
PER_POST = 20
TEXT = 400
RECENT, FRESH, STALE = timedelta(days=7), timedelta(hours=3), timedelta(hours=24)


def _when(v):
    if not v:
        return None
    try:
        t = datetime.fromisoformat(str(v).replace("Z", "+00:00").replace("+0000", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _item(text, likes, at, by, reply=False):
    return {"text": " ".join((text or "").split())[:TEXT], "likes": int(likes or 0), "at": at, "by": by or "",
            "reply": reply}


def fb_comments(acct, post_id):
    p = {"filter": "stream", "limit": 200, "access_token": acct["page_token"],
         "fields": "id,message,created_time,like_count,is_hidden,parent{id},from{id,name}"}
    r = requests.get(G + post_id + "/comments", params=p, timeout=30).json()
    if "error" in r:  # some logins can't read commenter names: try once without them
        p["fields"] = p["fields"].replace("from{id,name}", "from{id}")
        r = requests.get(G + post_id + "/comments", params=p, timeout=30).json()
    if "error" in r:
        raise RuntimeError(r["error"].get("message", "facebook error"))
    out = []
    for c in r.get("data", []):
        who = c.get("from") or {}
        if c.get("is_hidden") or who.get("id") == acct.get("page_id"):
            continue
        out.append(dict(_item(c.get("message"), c.get("like_count"), c.get("created_time"), who.get("name"),
                              bool(c.get("parent"))), id=c["id"]))
    return out


def ig_comments(acct, media_id):
    r = requests.get(G + media_id + "/comments", params={
        "limit": 100, "access_token": acct["page_token"],
        "fields": "id,text,timestamp,like_count,username,hidden,replies{id,text,timestamp,like_count,username,hidden}"},
        timeout=30).json()
    if "error" in r:
        raise RuntimeError(r["error"].get("message", "instagram error"))
    out = []
    for c in r.get("data", []):
        for x, rep in [(c, False)] + [(y, True) for y in (c.get("replies") or {}).get("data", [])]:
            if x.get("hidden") or x.get("username") == acct.get("ig_username"):
                continue
            out.append(dict(_item(x.get("text"), x.get("like_count"), x.get("timestamp"), x.get("username"), rep),
                            id=x["id"]))
    return out


def yt_comments(token, video_id):
    r = requests.get(YT + "commentThreads", params={
        "part": "snippet,replies", "videoId": video_id, "maxResults": 100, "order": "relevance",
        "textFormat": "plainText"}, headers={"Authorization": f"Bearer {token}"}, timeout=30).json()
    if "error" in r:
        raise RuntimeError((r["error"].get("message") or "youtube error")[:160])
    out = []
    for t in r.get("items", []):
        own = t["snippet"].get("channelId")
        tops = [(t["snippet"]["topLevelComment"], False)] + [(c, True) for c in (t.get("replies") or {}).get("comments", [])]
        for c, rep in tops:
            s = c["snippet"]
            if (s.get("authorChannelId") or {}).get("value") == own:
                continue
            out.append(dict(_item(s.get("textDisplay"), s.get("likeCount"), s.get("publishedAt"),
                                  s.get("authorDisplayName"), rep), id=c["id"]))
    return out


def _readers(channel):
    """{platform: fn(post id) -> comments} for the logins this channel has."""
    fns = {}
    fb, ig = store.meta_account(channel, "facebook"), store.account(f"meta:{channel}")
    if fb:
        fns["facebook"] = lambda pid, a=fb: fb_comments(a, pid)
    if ig and ig.get("ig_user_id"):
        fns["instagram"] = lambda pid, a=ig: ig_comments(a, pid)
    if store.account(f"youtube:{channel}"):
        try:
            from .publishers import youtube
            tok, _ = youtube._access_token(channel)
            fns["youtube"] = lambda pid, t=tok: yt_comments(t, pid)
        except Exception:  # noqa: BLE001  no YouTube comments this run
            pass
    return fns


def due(row, last, now):
    """Read this post's comments again? last = [comment count, iso time of that read] or None."""
    if not last:
        return True
    count, at = last
    t, posted = _when(at), _when(row.get("at"))
    if count != row.get("comments") or not t:
        return True
    age = now - t
    return age > STALE or (posted is not None and now - posted < RECENT and age > FRESH)


def build(out, prev=None, now=None, readers=None):
    """Top comments for out (stats.pull's result). prev = last run's out["top_comments"] (or None)."""
    now = now or datetime.now(timezone.utc)
    prev = prev or {}
    old_items, old_read = {}, prev.get("read") or {}
    for it in prev.get("items") or []:
        old_items.setdefault(f"{it['c']}|{it['p']}|{it['post']}", []).append(it)
    readers = {} if readers is None else readers
    jobs, keep, read, notes = [], [], {}, []
    for c, plats in (out.get("channels") or {}).items():
        if c not in readers:
            readers[c] = _readers(c)
        for p, rows in plats.items():
            if p not in PLATFORMS or p not in readers.get(c, {}):
                continue
            for r in rows or []:
                if r.get("publish_at") or not r.get("comments"):
                    continue
                key = f"{c}|{p}|{r['id']}"
                if due(r, old_read.get(key), now):
                    jobs.append((key, c, p, r))
                else:
                    keep += old_items.get(key, [])
                    read[key] = old_read[key]

    def run(job):
        key, c, p, r = job
        try:
            got = readers[c][p](r["id"])
        except Exception as e:  # noqa: BLE001  keep last run's comments for this post
            return key, None, f"{c} {p}: {e}"
        top = sorted((x for x in got if x["likes"] > 0), key=lambda x: -x["likes"])[:PER_POST]
        return key, [dict(x, c=c, p=p, post=r["id"]) for x in top], [r.get("comments"), now.isoformat(timespec="minutes")]

    with ThreadPoolExecutor(8) as ex:
        for key, items, info in ex.map(run, jobs):
            if items is None:
                notes.append(info)
                keep += old_items.get(key, [])
                if key in old_read:
                    read[key] = old_read[key]
            else:
                keep += items
                read[key] = info
    keep.sort(key=lambda x: (-x["likes"], x.get("at") or ""))
    if notes:
        out.setdefault("notes", []).append(f"top comments: {len(notes)} posts unreadable ({notes[0][:160]})")
    return {"items": keep, "read": read, "fetched": len(jobs)}
