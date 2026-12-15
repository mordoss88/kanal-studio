"""New channel setup, one command per step (docs/NEW_CHANNEL.md).

  python3 -m autopilot channel handles komatranstv zanimljivapoljoprivreda   # free on TikTok / YouTube?
  python3 -m autopilot channel new kombend --name "Koma Trans" --platforms facebook,youtube --slots 13:00,18:00
  python3 -m autopilot channel status kombend      # what is linked, and the exact next step for each platform
  python3 -m autopilot channel go-live kombend     # unpause its queued videos once every platform is linked

Pages, channels and accounts can't be created through any API (Meta, YouTube, TikTok),
so 'new' only writes the config; the person makes the accounts, then 'status' hands out
the login links and 'go-live' flips autopilot on for the queued videos.
"""
import re

import requests

from . import store

UA = {"User-Agent": "Mozilla/5.0"}
PLATFORMS = ("facebook", "instagram", "youtube", "tiktok")


def handle_free(handle):
    """{'tiktok': True/False/None, 'youtube': ...}; True = free. None = couldn't tell."""
    h = handle.lstrip("@")
    out = {}
    try:
        t = requests.get(f"https://www.tiktok.com/@{h}", headers=UA, timeout=20).text
        m = re.search(r'"statusCode":(\d+)', t)
        out["tiktok"] = None if not m else m.group(1) != "0"
    except requests.RequestException:
        out["tiktok"] = None
    try:
        r = requests.get(f"https://www.youtube.com/@{h}", headers=UA, timeout=20)
        out["youtube"] = r.status_code == 404 if r.status_code in (200, 404) else None
        if r.status_code == 200 and 'property="og:title"' not in r.text:
            out["youtube"] = True
    except requests.RequestException:
        out["youtube"] = None
    return out


def new(cid, name, platforms, slots, language="sr", handle=None, note=None):
    data = store.load_json(store.CHANNELS)
    if cid in data["channels"]:
        raise SystemExit(f"Channel '{cid}' already exists in channels.json")
    bad = [p for p in platforms if p not in PLATFORMS]
    if bad:
        raise SystemExit(f"Unknown platform(s): {bad}")
    ch = {"tracker_profiles": [cid], "language": language, "platforms": platforms,
          "slots": {"weekdays": slots, "weekend": slots}}
    if {"facebook", "instagram"} & set(platforms):
        ch["meta"] = {"page_name": name, "require_name": True}
    if "youtube" in platforms:
        ch["youtube"] = {"category_id": 22, "audited": False, "handle": f"@{handle}" if handle else None}
    if note:
        ch["note"] = note
    data["channels"][cid] = ch
    store.save_json(store.CHANNELS, data)
    return ch


def _linked(cid, ch, platform):
    if platform in ("facebook", "instagram"):
        a = store.meta_account(cid, platform)
        if not a:
            return False
        return bool(a.get("ig_user_id")) if platform == "instagram" else True
    return bool(store.account(f"{platform}:{cid}"))


def _next_step(cid, ch, platform):
    if platform in ("facebook", "instagram"):
        page = ch.get("meta", {}).get("page_name", "?")
        s = (f"Graph API Explorer > app Autopilot > Get Page Access Token > tick '{page}' > Generate, then: "
             f"python3 -m autopilot auth meta {cid} --user-token <token>")
        if platform == "instagram":
            s = (f"Link the Instagram account to the FB page '{page}' (Instagram app > Settings > Accounts Center), "
                 "then repeat the FB token step. " + s)
        return s
    if platform == "youtube":
        from .publishers import youtube
        try:
            url = youtube.auth_url()
        except SystemExit:
            url = "(run where GOOGLE_CLIENT_ID is set)"
        return (f"Sign in as the channel's Google account and open {url} ; paste the http://localhost/?code=... "
                f"address into: python3 -m autopilot auth youtube {cid} --url '<address>'")
    if platform == "tiktok":
        from .publishers import tiktok
        try:
            url = tiktok.auth_url(cid)
        except SystemExit:
            url = "(run where TIKTOK_CLIENT_KEY is set)"
        return f"Log in to TikTok as the channel on the phone/browser and open {url} (callback saves it via tiktok-auth.yml)"
    return "?"


def status(cid):
    ch = store.channels().get(cid)
    if not ch:
        raise SystemExit(f"No channel '{cid}' in channels.json")
    out = {"channel": cid, "manual": bool(ch.get("manual")), "platforms": {}}
    for p in ch.get("platforms", []):
        ok = _linked(cid, ch, p)
        out["platforms"][p] = "linked" if ok else _next_step(cid, ch, p)
    queued = [v for v in store.tracker()["videos"]
              if v.get("profile") in ch.get("tracker_profiles", [cid]) and v.get("status") == "scheduled"]
    out["queued"] = len(queued)
    out["queued_paused"] = sum(1 for v in queued if not v.get("autopilot"))
    out["ready_to_go_live"] = all(_linked(cid, ch, p) for p in ch.get("platforms", []))
    return out


def go_live(cid, dry_run=False, only_linked=False):
    """Turn autopilot on for the channel's queued, future videos. Refuses while a platform they need is unlinked,
    unless only_linked: then videos are limited to the linked platforms."""
    ch = store.channels().get(cid) or {}
    linked = {p for p in ch.get("platforms", []) if _linked(cid, ch, p)}
    now = store.now_local()
    changed, blocked = [], []
    data = store.tracker()
    for v in data["videos"]:
        if v.get("profile") not in ch.get("tracker_profiles", [cid]) or v.get("status") != "scheduled":
            continue
        slot = store.parse_slot(v.get("scheduled"))
        if v.get("autopilot") or not slot or slot < now:
            continue
        want = v.get("autopilot_platforms") or ch.get("platforms", [])
        missing = [p for p in want if p not in linked]
        if missing and not only_linked:
            blocked.append({"video": v["id"], "missing": missing})
            continue
        plats = [p for p in want if p in linked]
        if not plats:
            blocked.append({"video": v["id"], "missing": missing})
            continue
        if not dry_run:
            v.update(autopilot=True, autopilot_platforms=plats, went_live=store.now_local().strftime("%Y-%m-%d %H:%M"))
        changed.append({"video": v["id"], "slot": v["scheduled"], "platforms": plats})
    if changed and not dry_run:
        store.save_tracker(data)
    return {"unpaused": changed, "blocked": blocked, "dry_run": dry_run}
