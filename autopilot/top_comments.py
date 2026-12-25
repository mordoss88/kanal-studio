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
PAGES = 10   # at most this many pages of comments per post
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


def _more(r):
    """All rows of a Graph answer, following paging.next (a full URL that carries the token)."""
    rows = list(r.get("data", []))
    for _ in range(PAGES - 1):
        url = (r.get("paging") or {}).get("next")
        if not url:
            break
        r = requests.get(url, timeout=30).json()
        if "error" in r:
            raise RuntimeError(r["error"].get("message", "graph error"))
        rows += r.get("data", [])
    return rows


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
    for c in _more(r):
        who = c.get("from") or {}
        if c.get("is_hidden") or who.get("id") == acct.get("page_id"):
            continue
        out.append(dict(_item(c.get("message"), c.get("like_count"), c.get("created_time"), who.get("name"),
                              bool(c.get("parent"))), id=c["id"], uid=who.get("id"),
                        url=f"https://www.facebook.com/{who['id']}" if who.get("id") else ""))
    return out


def ig_comments(acct, media_id):
    r = requests.get(G + media_id + "/comments", params={
        "limit": 100, "access_token": acct["page_token"],
        "fields": "id,text,timestamp,like_count,username,hidden,replies{id,text,timestamp,like_count,username,hidden}"},
        timeout=30).json()
    if "error" in r:
        raise RuntimeError(r["error"].get("message", "instagram error"))
    out = []
    for c in _more(r):
        for x, rep in [(c, False)] + [(y, True) for y in (c.get("replies") or {}).get("data", [])]:
            if x.get("hidden") or x.get("username") == acct.get("ig_username"):
                continue
            out.append(dict(_item(x.get("text"), x.get("like_count"), x.get("timestamp"), x.get("username"), rep),
                            id=x["id"], uid=x.get("username"),
                            url=f"https://www.instagram.com/{x['username']}/" if x.get("username") else ""))
    return out


def yt_comments(token, video_id):
    p = {"part": "snippet,replies", "videoId": video_id, "maxResults": 100, "order": "relevance",
         "textFormat": "plainText"}
    items = []
    for _ in range(PAGES):
        r = requests.get(YT + "commentThreads", params=p, headers={"Authorization": f"Bearer {token}"}, timeout=30).json()
        if "error" in r:
            raise RuntimeError((r["error"].get("message") or "youtube error")[:160])
        items += r.get("items", [])
        if not r.get("nextPageToken"):
            break
        p["pageToken"] = r["nextPageToken"]
    out = []
    for t in items:
        own = t["snippet"].get("channelId")
        tops = [(t["snippet"]["topLevelComment"], False)] + [(c, True) for c in (t.get("replies") or {}).get("comments", [])]
        for c, rep in tops:
            s = c["snippet"]
            uid = (s.get("authorChannelId") or {}).get("value")
            if uid == own:
                continue
            out.append(dict(_item(s.get("textDisplay"), s.get("likeCount"), s.get("publishedAt"),
                                  s.get("authorDisplayName"), rep), id=c["id"],
                            uid=uid, url=f"https://www.youtube.com/channel/{uid}" if uid else ""))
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


def build(out, prev=None, now=None, readers=None, cache=None):
    """Top comments for out (stats.pull's result). prev = last run's out["top_comments"] (or None).
    cache (fans.py) = who commented per post: every post read here updates it, and a post missing from it is read."""
    from . import fans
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
                if due(r, old_read.get(key), now) or (cache is not None and key not in cache):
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
        if cache is not None:
            cache[key] = fans.tally(got)
        top = sorted((x for x in got if x["likes"] > 0), key=lambda x: -x["likes"])[:PER_POST]
        items = [dict({k: v for k, v in x.items() if k not in ("uid", "url")}, c=c, p=p, post=r["id"]) for x in top]
        return key, items, [r.get("comments"), now.isoformat(timespec="minutes")]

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
