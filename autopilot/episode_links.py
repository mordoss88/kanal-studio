"""Episode links for drama captions (Milos, 2026-12-03): every episode points to the previous one,
the next one (once it exists), to Part 1 and (YouTube) to the all-episodes playlist, so a new viewer can start from the beginning.

    python3 -m autopilot links [--dry-run]      # (re)write the links on all Kampala Hearts YouTube + Facebook posts

Links live in a block that starts with MARKER, so running it again replaces the block instead of adding a second one.
Platform ids come from dramas/kampala-hearts/manifest.json: episode['youtube']['id'] and episode['facebook_id'].
Instagram captions can't hold clickable links and TikTok has no caption edit API, so those are left alone.
"""
import re, requests
from . import store
from .publishers import youtube

MAN = store.ROOT / "dramas/kampala-hearts/manifest.json"
MARKER = "▶ Watch from the start"
PLAYLIST = "https://www.youtube.com/playlist?list=PLX8c_goon0Xk"
YT_URL = "https://youtube.com/shorts/{}"
FB_URL = "https://www.facebook.com/reel/{}"


def label(e):
    if e.get("season") == 2:
        return f"S2 Part {e['n'] - 11}"
    return "Grand Finale" if e["n"] == 11 else f"Part {e['n']}"


def block(platform, prev, first, playlist=True, nxt=None):
    """prev/first/nxt: (label, id) or None. Returns the text block (empty if nothing to link)."""
    url = YT_URL if platform == "youtube" else FB_URL
    lines = []
    if first:
        lines.append(f"{MARKER}: {first[0]} 👉 {url.format(first[1])}")
    if prev:
        lines.append(f"⏪ Previous episode: {prev[0]} 👉 {url.format(prev[1])}")
    if nxt:
        lines.append(f"⏩ Next episode: {nxt[0]} 👉 {url.format(nxt[1])}")
    if platform == "youtube" and playlist:
        lines.append(f"📺 All episodes in order 👉 {PLAYLIST}")
    return "\n".join(lines)


def with_block(desc, blk):
    """Put blk right before the hashtag line (or at the end), replacing an old block."""
    lines = [l for l in desc.rstrip().split("\n")
             if not l.startswith((MARKER, "⏪ Previous episode", "⏩ Next episode", "📺 All episodes in order"))]
    tags = [i for i, l in enumerate(lines) if l.strip().startswith("#")]
    at = tags[-1] if tags else len(lines)
    return "\n".join(lines[:at] + ([blk] if blk else []) + lines[at:]).strip()


def links_for(episodes, platform, idx):
    """Links for episode idx (list index into episodes that have an id on this platform)."""
    key = (lambda e: e.get("youtube", {}).get("id")) if platform == "youtube" else (lambda e: e.get("facebook_id"))
    e = episodes[idx]
    season = [x for x in episodes if x.get("season", 1) == e.get("season", 1) and key(x)]
    first = season[0] if season and season[0] is not e else None
    earlier = [x for x in season if x["n"] < e["n"]]
    prev = earlier[-1] if earlier and earlier[-1] is not first else None
    later = [x for x in season if x["n"] > e["n"]]
    nxt = later[0] if later else None
    return block(platform, prev and (label(prev), key(prev)), first and (label(first), key(first)),
                 nxt=nxt and (label(nxt), key(nxt)))


def _yt_update(token, vid, new_desc, snippet):
    body = {"id": vid, "snippet": {"title": snippet["title"], "description": new_desc,
                                   "categoryId": snippet["categoryId"], "tags": snippet.get("tags", [])}}
    r = requests.put("https://www.googleapis.com/youtube/v3/videos", params={"part": "snippet"},
                     headers={"Authorization": f"Bearer {token}"}, json=body)
    r.raise_for_status()


def discover(eps, token, page, log=print):
    """Fill missing youtube.id / facebook_id in the manifest by matching the episode title in
    'Kampala Hearts ... <title>' posts, so hand-posted or newly posted episodes get linked too."""
    changed = False
    fb = requests.get(f"https://graph.facebook.com/v27.0/{page['page_id']}/videos",
                      params={"fields": "id,description", "limit": 100, "access_token": page["page_token"]}).json().get("data", [])
    yt = []
    ch = requests.get("https://www.googleapis.com/youtube/v3/channels", params={"part": "contentDetails", "mine": "true"},
                      headers={"Authorization": f"Bearer {token}"}).json()
    if ch.get("items"):
        up = ch["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
        yt = requests.get("https://www.googleapis.com/youtube/v3/playlistItems", params={"part": "snippet", "playlistId": up, "maxResults": 50},
                          headers={"Authorization": f"Bearer {token}"}).json().get("items", [])
    def hit(text, e):
        first = (text or "").split("\n")[0].lower()
        return "kampala hearts" in first and e["title"].lower() in first and (e.get("season", 1) == 2) == ("s2" in first or "season 2" in first)
    for e in eps:
        if not e.get("facebook_id"):
            m = [v["id"] for v in fb if hit(v.get("description"), e)]
            if len(m) == 1:
                e["facebook_id"] = m[0]; changed = True; log(f"found facebook {label(e)} {m[0]}")
        if not e.get("youtube", {}).get("id"):
            m = [v["snippet"]["resourceId"]["videoId"] for v in yt if hit(v["snippet"]["title"], e)]
            if len(m) == 1:
                e.setdefault("youtube", {})["id"] = m[0]; changed = True; log(f"found youtube {label(e)} {m[0]}")
    return changed


def run(dry_run=False, log=print):
    man = store.load_json(MAN)
    eps = man["episodes"]
    tok, _ = youtube._access_token("lovelies")
    if discover(eps, tok, store.account("meta:lovelies"), log) and not dry_run:
        fresh = store.load_json(MAN)
        for e, f in zip(eps, fresh["episodes"]):
            if e["n"] == f["n"]:
                if e.get("facebook_id"): f["facebook_id"] = e["facebook_id"]
                if e.get("youtube", {}).get("id"): f.setdefault("youtube", {})["id"] = e["youtube"]["id"]
        store.save_json(MAN, fresh)
    # YouTube
    token, _ = youtube._access_token("lovelies")
    ids = [e["youtube"]["id"] for e in eps if e.get("youtube", {}).get("id")]
    items = {}
    for i in range(0, len(ids), 50):
        r = requests.get("https://www.googleapis.com/youtube/v3/videos", params={"part": "snippet", "id": ",".join(ids[i:i + 50])},
                         headers={"Authorization": f"Bearer {token}"}).json()
        items.update({v["id"]: v["snippet"] for v in r.get("items", [])})
    for i, e in enumerate(eps):
        vid = e.get("youtube", {}).get("id")
        if not vid or vid not in items:
            continue
        new = with_block(items[vid]["description"], links_for(eps, "youtube", i))
        if new != items[vid]["description"]:
            log(f"youtube {label(e)} {vid}: links {'(dry)' if dry_run else 'updated'}")
            if not dry_run:
                _yt_update(token, vid, new, items[vid])
    # Facebook
    a = store.account("meta:lovelies")
    for i, e in enumerate(eps):
        fid = e.get("facebook_id")
        if not fid:
            continue
        cur = requests.get(f"https://graph.facebook.com/v27.0/{fid}", params={"fields": "description", "access_token": a["page_token"]}).json()
        if "error" in cur:   # Business Suite gives a scheduled reel a new id when it goes live: forget it, rediscover next run
            log(f"facebook {label(e)} {fid}: gone ({cur['error'].get('message','')[:60]}), will rediscover")
            if not dry_run:
                fresh = store.load_json(MAN)
                for f in fresh["episodes"]:
                    if f["n"] == e["n"] and f.get("facebook_id") == fid:
                        f["facebook_id_old"] = f.pop("facebook_id")
                store.save_json(MAN, fresh)
            continue
        old = cur.get("description", "")
        new = with_block(old, links_for(eps, "facebook", i))
        if new != old:
            log(f"facebook {label(e)} {fid}: links {'(dry)' if dry_run else 'updated'}")
            if not dry_run:
                r = requests.post(f"https://graph.facebook.com/v27.0/{fid}", data={"description": new, "access_token": a["page_token"]}).json()
                if "error" in r:
                    log(f"  failed: {r['error'].get('message')}")
