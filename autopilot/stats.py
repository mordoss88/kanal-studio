"""Pull views/likes/comments from every connected platform into stats/stats.json
and onto each tracker video (video["stats"][platform]).

Works with whatever permissions the logins have: Meta views need read_insights
(Facebook) and instagram_manage_insights (Instagram); without them only likes
and comments come back. TikTok needs the video.list and user.info.stats scopes
(Display API) on a login made after they were added (tiktok_tokens.py auth).
"""
import difflib
import json
import requests

from . import store

G = "https://graph.facebook.com/v27.0/"
YT = "https://www.googleapis.com/youtube/v3/"
OUT = store.ROOT / "stats" / "stats.json"


def _norm(text):
    return " ".join((text or "").split())[:40].lower()


def _similar(a, b):
    a, b = " ".join((a or "").split())[:220].lower(), " ".join((b or "").split())[:220].lower()
    return bool(a and b) and difflib.SequenceMatcher(None, a, b).ratio() > 0.6


def _ig(a):
    t = a["page_token"]
    rows = []
    r = requests.get(G + a["ig_user_id"] + "/media", params={
        "fields": "id,caption,timestamp,permalink,like_count,comments_count,media_product_type",
        "limit": 50, "access_token": t}).json()
    for m in r.get("data", []):
        row = {"id": m["id"], "caption": m.get("caption", ""), "at": m.get("timestamp"),
               "url": m.get("permalink"), "likes": m.get("like_count"),
               "comments": m.get("comments_count")}
        metrics = "views,reach,shares,saved"
        if m.get("media_product_type") == "REELS":   # watch time exists for reels only (asking it of a photo fails the call)
            metrics += ",ig_reels_avg_watch_time"
        ins = requests.get(G + m["id"] + "/insights", params={"metric": metrics, "access_token": t}).json()
        for x in ins.get("data", []):
            if x["name"] == "ig_reels_avg_watch_time":
                row["avg_watch_s"] = round(x["values"][0]["value"] / 1000, 1)
            else:
                row[x["name"]] = x["values"][0]["value"]
        rows.append(row)
    return rows


def _fb_time(v):
    """Graph returns scheduled_publish_time as a unix timestamp or an ISO string."""
    if not v:
        return None
    from datetime import datetime, timezone
    if isinstance(v, (int, float)) or str(v).isdigit():
        return datetime.fromtimestamp(int(v), timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+0000")
    try:  # same shape as Graph's created_time, so the dashboard's text sort stays right
        return datetime.fromisoformat(str(v)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+0000")
    except ValueError:
        return str(v)


def _fb_slots():
    """Facebook reel id -> the slot autopilot scheduled it for (from tracker/data/videos)."""
    out = {}
    if not store.has_tracker():
        return out
    for v in store.tracker().get("videos", []):
        fb = (v.get("publish") or {}).get("facebook")
        if isinstance(fb, dict) and fb.get("id") and fb.get("scheduled_for"):
            out[str(fb["id"])] = fb["scheduled_for"]
    return out


def fb_watch(ins, length):
    """Watch time from a reel's video_insights (2026-12-15: judge hooks by retention, not views).
    avg_watch_s = average seconds watched; watched_pct = that share of the video's length;
    hold_3s = share of viewers still watching at about 3 s, read off the retention graph, whose
    points are spread evenly over the video's length (one per ~second on a short reel)."""
    out = {}
    vals = {x["name"]: (x.get("values") or [{}])[0].get("value") for x in (ins or {}).get("data", [])}
    avg = vals.get("post_video_avg_time_watched")
    if isinstance(avg, (int, float)) and avg > 0:
        out["avg_watch_s"] = round(avg / 1000, 1)
        if length:
            out["length_s"] = round(float(length), 1)
            out["watched_pct"] = round(min(100.0, avg / 10 / float(length)), 1)
    graph = vals.get("post_video_retention_graph")
    if isinstance(graph, dict) and graph and length:
        pts = sorted((int(k), float(v)) for k, v in graph.items() if str(k).isdigit())
        if len(pts) > 1:
            i = min(len(pts) - 1, round(3 / float(length) * (len(pts) - 1)))
            out["hold_3s"] = round(pts[i][1] * 100)
    return out


def yt_watch(token, start="2026-11-01"):
    """{video id: {avg_watch_s, watched_pct}} from the YouTube Analytics API, lifetime of the channel.
    Needs the YouTube Analytics API switched on in the Google Cloud project; until then it raises and
    pull() writes a note (the rest of the stats are unaffected)."""
    import datetime as _dt
    r = requests.get("https://youtubeanalytics.googleapis.com/v2/reports", params={
        "ids": "channel==MINE", "startDate": start, "endDate": _dt.date.today().isoformat(),
        "metrics": "views,averageViewDuration,averageViewPercentage", "dimensions": "video",
        "sort": "-views", "maxResults": 200}, headers={"Authorization": f"Bearer {token}"})
    data = r.json()
    if r.status_code >= 400:
        msg = (data.get("error") or {}).get("message", r.text)[:160]
        raise RuntimeError(f"YouTube Analytics {r.status_code}: {msg}")
    return {row[0]: {"avg_watch_s": round(float(row[2]), 1), "watched_pct": round(float(row[3]), 1)}
            for row in data.get("rows") or []}


def _fb(a):
    t = a["page_token"]
    rows = []
    slots = _fb_slots()
    r = requests.get(G + a["page_id"] + "/video_reels", params={
        "fields": "id,description,created_time,published,scheduled_publish_time,permalink_url,views,length,"
                  "likes.summary(true).limit(0),comments.summary(true).limit(0)",
        "limit": 50, "access_token": t}).json()
    for v in r.get("data", []):
        row = {"id": v["id"], "caption": v.get("description", ""), "at": v.get("created_time"),
               "url": "https://facebook.com" + v.get("permalink_url", ""),
               "likes": v.get("likes", {}).get("summary", {}).get("total_count"),
               "comments": v.get("comments", {}).get("summary", {}).get("total_count"),
               "views": v.get("views")}
        # A natively scheduled reel keeps its upload time in created_time (and Graph drops
        # scheduled_publish_time once it is live), so take the slot we scheduled it for instead,
        # and mark not-yet-live reels with publish_at so the dashboard shows them as Scheduled.
        slot = _fb_time(v.get("scheduled_publish_time") or slots.get(v["id"]))
        if slot:
            row["at"] = slot
            if v.get("published") is False:
                row["publish_at"] = slot
        ins = requests.get(G + v["id"] + "/video_insights", params={"access_token": t}).json()
        for x in ins.get("data", []):
            if x["name"] in ("blue_reels_play_count", "fb_reels_total_plays"):
                row["views"] = x["values"][0]["value"]
        row.update(fb_watch(ins, v.get("length")))
        rows.append(row)
    return rows


def _yt(channel, out=None):
    from .publishers import youtube
    tok, _ = youtube._access_token(channel)
    h = {"Authorization": f"Bearer {tok}"}
    ch = requests.get(YT + "channels", params={"part": "contentDetails,statistics", "mine": "true"}, headers=h).json()
    st = ch["items"][0].get("statistics", {})
    if out is not None and not st.get("hiddenSubscriberCount") and st.get("subscriberCount") is not None:
        out.setdefault("followers", {}).setdefault(channel, {})["youtube"] = int(st["subscriberCount"])
    uploads = ch["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
    ids = [i["contentDetails"]["videoId"] for i in requests.get(
        YT + "playlistItems", params={"part": "contentDetails", "playlistId": uploads, "maxResults": 50},
        headers=h).json().get("items", [])]
    rows = []
    if ids:
        for v in requests.get(YT + "videos", params={"part": "snippet,statistics,status", "id": ",".join(ids)},
                              headers=h).json().get("items", []):
            s = v.get("statistics", {})
            rows.append({"id": v["id"], "caption": v["snippet"].get("description", ""),
                         "title": v["snippet"]["title"], "at": v["snippet"].get("publishedAt"),
                         "privacy": v["status"]["privacyStatus"], "publish_at": v["status"].get("publishAt"),
                         "url": f"https://youtube.com/shorts/{v['id']}",
                         "views": int(s.get("viewCount", 0)), "likes": int(s.get("likeCount", 0)),
                         "comments": int(s.get("commentCount", 0))})
    try:
        watch = yt_watch(tok)
        for row in rows:
            row.update(watch.get(row["id"], {}))
    except Exception as e:  # noqa: BLE001  views still count without watch time
        if out is not None:
            out.setdefault("_yt_watch_errors", []).append(f"{channel}: {e}")
    return rows


def _tt_time(ts):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(int(ts), timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+0000") if ts else None


def _tt(channel):
    from .publishers import tiktok
    rows = []
    for v in tiktok.list_videos(channel):
        rows.append({"id": str(v["id"]), "caption": v.get("video_description") or v.get("title") or "",
                     "at": _tt_time(v.get("create_time")), "url": v.get("share_url"),
                     "views": v.get("view_count"), "likes": v.get("like_count"),
                     "comments": v.get("comment_count"), "shares": v.get("share_count")})
    return rows


def _followers(a):
    t = a["page_token"]
    out = {}
    r = requests.get(G + a["page_id"], params={"fields": "followers_count", "access_token": t}).json()
    out["facebook"] = r.get("followers_count")
    r = requests.get(G + a["ig_user_id"], params={"fields": "followers_count", "access_token": t}).json()
    out["instagram"] = r.get("followers_count")
    return out


def _img(url, headers=None):
    import base64
    r = requests.get(url, headers=headers, timeout=30)
    r.raise_for_status()
    return f"data:{r.headers.get('content-type', 'image/jpeg').split(';')[0]};base64," + base64.b64encode(r.content).decode()


def _avatars(name, meta):
    out = {}
    if meta:
        try:
            out["facebook"] = _img(G + meta["page_id"] + f"/picture?width=96&height=96&access_token={meta['page_token']}")
        except Exception:
            pass
        try:
            u = requests.get(G + meta["ig_user_id"], params={"fields": "profile_picture_url",
                                                              "access_token": meta["page_token"]}).json().get("profile_picture_url")
            if u:
                out["instagram"] = _img(u)
        except Exception:
            pass
    if store.account(f"youtube:{name}"):
        try:
            from .publishers import youtube
            tok, _ = youtube._access_token(name)
            h = {"Authorization": f"Bearer {tok}"}
            it = requests.get(YT + "channels", params={"part": "snippet", "mine": "true"}, headers=h).json()["items"][0]
            out["youtube"] = _img(it["snippet"]["thumbnails"]["default"]["url"])
        except Exception:
            pass
    return out


def _tt_profile(name, out, notes):
    """TikTok follower count and avatar, when that channel has a TikTok login with user.info.stats."""
    from .publishers import tiktok
    try:
        u = tiktok.user_info(name)
    except Exception as e:
        notes.append(f"{name} tiktok profile: {e}")
        return
    if u.get("follower_count") is not None:
        out.setdefault("followers", {}).setdefault(name, {})["tiktok"] = u["follower_count"]
    if u.get("avatar_url"):
        try:
            out.setdefault("avatars", {}).setdefault(name, {})["tiktok"] = _img(u["avatar_url"])
        except Exception:
            pass


def pull(write_tracker=True):
    out, notes = {"at": store.now_local().isoformat(timespec="minutes"), "channels": {}}, []
    for name in store.channels():
        res = {}
        meta = store.account(f"meta:{name}")
        fbmeta = store.meta_account(name, "facebook")   # FB may live on another Page (meta.fb_account)
        out.setdefault("avatars", {})[name] = _avatars(name, meta)
        if meta and fbmeta is not meta:   # never the old page's picture (old Poljo FB, retired 2026-12-16)
            out["avatars"][name].pop("facebook", None)
        if meta and fbmeta and fbmeta is not meta:
            try:
                out["avatars"][name]["facebook"] = _img(G + fbmeta["page_id"] + f"/picture?width=96&height=96&access_token={fbmeta['page_token']}")
            except Exception:
                pass
        if meta:
            try:
                out.setdefault("followers", {})[name] = _followers(meta)
                if fbmeta is not meta:   # the old page's count must never stand in for the new page
                    out["followers"][name].pop("facebook", None)
                if fbmeta and fbmeta is not meta:
                    out["followers"][name]["facebook"] = requests.get(G + fbmeta["page_id"], params={
                        "fields": "followers_count", "access_token": fbmeta["page_token"]}).json().get("followers_count")
            except Exception as e:
                notes.append(f"{name} followers: {e}")
            for p, fn, acct in (("instagram", _ig, meta), ("facebook", _fb, fbmeta)):
                if not acct:
                    notes.append(f"{name} {p}: no login")
                    continue
                try:
                    res[p] = fn(acct)
                except Exception as e:
                    notes.append(f"{name} {p}: {e}")
        if store.account(f"youtube:{name}"):
            try:
                res["youtube"] = _yt(name, out)
            except Exception as e:
                notes.append(f"{name} youtube: {e}")
        if store.account(f"tiktok:{name}"):
            _tt_profile(name, out, notes)
            try:
                res["tiktok"] = _tt(name)
            except Exception as e:
                notes.append(f"{name} tiktok: {e}")
        if res:
            out["channels"][name] = res
    for k in ("channels", "followers", "avatars"):   # e.g. kombend's TikTok shows inside poljoprivreda
        out[k] = store.fold_shown(out.get(k) or {})
    errs = out.pop("_yt_watch_errors", [])
    if errs:
        notes.append("YouTube watch time unavailable (" + errs[0] + (f", +{len(errs) - 1} more" if len(errs) > 1 else "")
                     + ")." + (" Switch on the YouTube Analytics API in the Google Cloud project to get it."
                               if "has not been used" in errs[0] or "is disabled" in errs[0] else ""))
    out["notes"] = notes
    store.save_json(OUT, out)
    if write_tracker:
        _to_tracker(out)
    return out


def _to_tracker(out):
    """Match posts to tracker videos by the start of the caption."""
    data = store.tracker()
    for v in data["videos"]:
        cap = v.get("caption") or ""
        if not cap and v.get("caption_file"):
            try:
                cap = (store.ROOT / v["caption_file"]).read_text(encoding="utf-8")
            except OSError:
                cap = ""
        key = _norm(cap)
        if not key:
            continue
        pub_ids = {p: r.get("id") for p, r in v.get("publish", {}).items()}
        for ch in out["channels"].values():
            for p, rows in ch.items():
                for r in rows:
                    if r["id"] == pub_ids.get(p) or _norm(r["caption"]) == key or _similar(cap, r["caption"]):
                        v.setdefault("stats", {})[p] = {k: r.get(k) for k in (
                            "views", "likes", "comments", "shares", "url") if r.get(k) is not None}
                        v["stats"]["updated"] = out["at"]
    store.save_tracker(data)
    _to_manifests(out)


def _ep_match(e, caption, title):
    first = (title or caption or "").split("\n")[0]
    t = e.get("title", "")
    if e["n"] == 1:
        return first.startswith("She saved a stranger") or first.endswith("Part 1: The Crash")
    if e["n"] == 2:
        return first.startswith("Never!") or first.endswith("Part 2: Never!")
    return f": {t}" in first


def _to_manifests(out):
    data = store.tracker()
    for d in data.get("dramas", []):
        ch = out["channels"].get(store.channel_for_profile(d["profile"])[0]) if d.get("profile") else None
        if not ch:
            continue
        path = store.ROOT / d["manifest"]
        m = store.load_json(path)
        for e in m.get("episodes", []):
            for p, rows in ch.items():
                for r in rows:
                    if _ep_match(e, r["caption"], r.get("title")):
                        e.setdefault("stats", {})[p] = {k: r.get(k) for k in (
                            "views", "likes", "comments", "shares", "url") if r.get(k) is not None}
                        e["stats"]["updated"] = out["at"]
        store.save_json(path, m)


def summary(out):
    lines = []
    for name, ch in out["channels"].items():
        for p, rows in ch.items():
            for r in sorted(rows, key=lambda r: r.get("at") or ""):
                label = (r.get("title") or r["caption"]).split("\n")[0][:45]
                lines.append(f"{name:9} {p:9} {str(r.get('views', '-')):>6} views {str(r.get('likes', '-')):>4} likes "
                             f"{str(r.get('comments', '-')):>3} comm  {label}")
    return "\n".join(lines + out["notes"])
