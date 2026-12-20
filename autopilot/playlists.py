"""YouTube playlists: create them and keep every upload in the right one.

  python3 -m autopilot playlists [--channel istorija] [--dry-run]

Config is playlists.json next to channels.json. A video goes to the playlists
listed for its YouTube id under 'videos', else to every playlist whose keyword
appears in its title/description. Needs the 'youtube' OAuth scope (re-run
'auth youtube <channel>' once if the token only has upload+readonly).
youtube.post() calls add_new() right after an upload, and 'run' calls sync(),
so new videos land in their playlists without anyone touching them.
"""
import re
import unicodedata

import requests

from . import store

API = "https://www.googleapis.com/youtube/v3"
CONF = store.TOOL_DIR / "playlists.json"
FOLD = str.maketrans({"đ": "dj", "Đ": "dj"})


def config():
    return store.load_json(CONF, {})


def _fold(text):
    t = (text or "").translate(FOLD).lower()
    t = unicodedata.normalize("NFKD", t)
    return "".join(c for c in t if not unicodedata.combining(c)) + " "


def keys_for(conf, vid, title, description=""):
    if vid in conf.get("videos", {}):
        return list(conf["videos"][vid])
    # match "title": descriptions carry links to other episodes ("Part 1: ..."),
    # so series channels match on the title alone.
    hay = " " + _fold(title) + " " + ("" if conf.get("match") == "title" else _fold(description))
    return [k for k, p in conf.get("playlists", {}).items()
            if any(kw in hay for kw in p.get("keywords", []))]


def _part(title):
    m = re.search(r"part\s*(\d+)", title or "", re.I)
    if m:
        return int(m.group(1))
    return 999 if re.search(r"finale|final", title or "", re.I) else 500


class YT:
    def __init__(self, channel):
        from .publishers import youtube
        token, self.who = youtube._access_token(channel)
        self.h = {"Authorization": f"Bearer {token}"}

    def get(self, path, **params):
        r = requests.get(f"{API}/{path}", params=params, headers=self.h)
        if r.status_code >= 400:
            raise RuntimeError(f"YouTube {path} {r.status_code}: {r.text[:300]}")
        return r.json()

    def post(self, path, part, body):
        r = requests.post(f"{API}/{path}", params={"part": part}, json=body, headers=self.h)
        if r.status_code >= 400:
            msg = r.text[:400]
            if "insufficient" in msg.lower() or r.status_code == 403 and "scope" in msg.lower():
                raise SystemExit("YouTube token lacks the 'youtube' scope. Run: autopilot auth youtube <channel>")
            raise RuntimeError(f"YouTube {path} {r.status_code}: {msg}")
        return r.json()

    def put(self, path, part, body):
        r = requests.put(f"{API}/{path}", params={"part": part}, json=body, headers=self.h)
        if r.status_code >= 400:
            raise RuntimeError(f"YouTube {path} PUT {r.status_code}: {r.text[:300]}")
        return r.json()

    def delete(self, path, **params):
        r = requests.delete(f"{API}/{path}", params=params, headers=self.h)
        if r.status_code >= 400:
            raise RuntimeError(f"YouTube {path} DELETE {r.status_code}: {r.text[:300]}")

    def pages(self, path, **params):
        items, token = [], None
        while True:
            d = self.get(path, maxResults=50, **({"pageToken": token} if token else {}), **params)
            items += d.get("items", [])
            token = d.get("nextPageToken")
            if not token:
                return items

    def uploads(self):
        ch = self.get("channels", part="contentDetails", mine="true")["items"][0]
        up = ch["contentDetails"]["relatedPlaylists"]["uploads"]
        ids = [i["contentDetails"]["videoId"] for i in self.pages("playlistItems", part="contentDetails", playlistId=up)]
        out = []
        for i in range(0, len(ids), 50):
            out += self.get("videos", part="snippet,status", id=",".join(ids[i:i + 50])).get("items", [])
        return out

    def items(self, pid):
        return [i["contentDetails"]["videoId"] for i in self.pages("playlistItems", part="contentDetails", playlistId=pid)]

    def entries(self, pid):
        return [(i["id"], i["contentDetails"]["videoId"]) for i in self.pages("playlistItems", part="contentDetails", playlistId=pid)]


def _when(v):
    return v["status"].get("publishAt") or v["snippet"].get("publishedAt") or ""


def _ensure(api, channel, key, p, existing, dry_run, log):
    pid = p.get("youtube_id")
    if pid:  # trust the saved id (a fresh playlist can take a while to show in listings)
        cur = existing.get(pid)
        if cur and (cur["snippet"]["title"] != p["title"]
                    or cur["snippet"].get("description", "") != p.get("description", "")):
            if dry_run:
                log.append(f"would rename playlist '{cur['snippet']['title']}' -> '{p['title']}'")
            else:
                api.put("playlists", "snippet", {"id": pid, "snippet": {
                    "title": p["title"], "description": p.get("description", ""),
                    "defaultLanguage": cur["snippet"].get("defaultLanguage")
                    or store.channels().get(channel, {}).get("language", "sr")}})
                log.append(f"updated playlist '{p['title']}'")
        return pid
    by_title = {pl["snippet"]["title"]: pl["id"] for pl in existing.values()}
    if p["title"] in by_title:
        pid = by_title[p["title"]]
    elif dry_run:
        log.append(f"would create playlist '{p['title']}'")
        return None
    else:
        pid = api.post("playlists", "snippet,status", {
            "snippet": {"title": p["title"], "description": p.get("description", ""),
                        "defaultLanguage": store.channels().get(channel, {}).get("language", "sr")},
            "status": {"privacyStatus": "public"}})["id"]
        log.append(f"created playlist '{p['title']}' {pid}")
    data = config()
    data[channel]["playlists"][key]["youtube_id"] = pid
    store.save_json(CONF, data)
    return pid


def sync(channel=None, dry_run=False, only_video=None):
    """Create missing playlists, then add every channel upload that is missing
    from the playlists it belongs to, in the playlist's order."""
    report = {}
    for name, conf in config().items():
        if name == "about" or (channel and name != channel) or not conf.get("playlists"):
            continue
        if not store.account(f"youtube:{name}"):
            report[name] = "no YouTube login"
            continue
        log = []
        api = YT(name)
        existing = {pl["id"]: pl for pl in api.pages("playlists", part="snippet", mine="true")}
        videos = api.uploads()
        for key, p in conf["playlists"].items():
            members = [v for v in videos if key in keys_for(conf, v["id"], v["snippet"]["title"], v["snippet"].get("description", ""))]
            if only_video and only_video not in [v["id"] for v in members]:
                continue
            if not members and not p.get("youtube_id"):
                continue
            pid = _ensure(api, name, key, p, existing, dry_run, log)
            try:
                entries = api.entries(pid) if pid else []
            except RuntimeError as e:
                if "404" not in str(e):
                    raise
                entries = []  # just created, not listable yet
            if p.get("strict") and not only_video:
                # strict: the playlist holds exactly its members, so deleted
                # videos and ones that belong elsewhere are taken out.
                ok = {v["id"] for v in members}
                for item_id, vid in entries:
                    if vid in ok:
                        continue
                    if dry_run:
                        log.append(f"would remove {vid} from {p['title']}")
                        continue
                    api.delete("playlistItems", id=item_id)
                    log.append(f"removed {vid} from {p['title']}")
                if not dry_run:
                    entries = [e for e in entries if e[1] in ok]
            have = [vid for _, vid in entries]
            sort = (lambda v: _part(v["snippet"]["title"])) if p.get("order") == "part" else _when
            members.sort(key=sort)
            for v in members:
                if v["id"] in have:
                    continue
                pos = sum(1 for m in members if m["id"] in have and sort(m) <= sort(v))
                if dry_run or not pid:
                    log.append(f"would add {v['id']} '{v['snippet']['title'][:50]}' -> {p['title']}")
                    continue
                api.post("playlistItems", "snippet", {"snippet": {
                    "playlistId": pid, "position": pos,
                    "resourceId": {"kind": "youtube#video", "videoId": v["id"]}}})
                have.insert(pos, v["id"])
                log.append(f"added {v['id']} '{v['snippet']['title'][:50]}' -> {p['title']} @{pos}")
        report[name] = log or ["nothing to do"]
    return report


def add_new(channel, video_id):
    """Called after an upload; never raises (a playlist problem must not fail a post)."""
    try:
        if not config().get(channel, {}).get("playlists"):
            return None
        r = sync(channel, only_video=video_id)
        return r.get(channel)
    except SystemExit as e:
        return [f"playlists skipped: {e}"]
    except Exception as e:  # noqa: BLE001
        return [f"playlists error: {type(e).__name__}: {e}"]
