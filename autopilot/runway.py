"""Scheduled-content runway: how many days ahead each profile has posts lined up.

`python3 -m autopilot runway` prints JSON with, per channel and platform, the
last scheduled date and the days left (last date minus today, Belgrade time).
Anything under MIN_DAYS is listed under "low". Exit code 0 always; the daily
check reads "low" and "errors".

Sources (union per platform):
- YouTube: Data API, private videos with a future publishAt (the only source).
- Facebook: Graph API page scheduled_posts (autopilot-scheduled) + planned rows.
- Instagram, TikTok: planned rows only (no API exposes their queues; TikTok
  goes through the inbox or by hand).
Planned rows come from:
- tracker.json videos of the channel's profiles with status scheduled and a
  future `scheduled` slot (platforms from autopilot_platforms + tiktok, or the
  free-text `platforms` field, else all four);
- ready/<folder>/raspored.md tables: | YYYY-MM-DD | HH:MM | video | platforms |
  (platforms: comma list of tiktok, instagram, facebook, youtube, or "all").
Koma Trans Bend (kombend) is excluded on purpose (Milos, 2026-12-02).
"""
import json
import re
from datetime import date, datetime, timezone

import requests

from . import store

MIN_DAYS = 3
PLATFORMS = ("facebook", "instagram", "youtube", "tiktok")
CHANNELS = {
    "istorija": {"label": "Istorija bez filtera", "raspored": ["ready/istorija-bez-filtera/raspored.md"]},
    "lovelies": {"label": "Kiki Tells / LoveLies",
                 "raspored": ["ready/lovelies-kampala-hearts/raspored.md", "ready/kiki/raspored.md"]},
}
G = "https://graph.facebook.com/v27.0/"
YT = "https://www.googleapis.com/youtube/v3/"
ALIASES = {"tiktok": "tiktok", "tt": "tiktok", "instagram": "instagram", "ig": "instagram", "insta": "instagram",
           "facebook": "facebook", "fb": "facebook", "youtube": "youtube", "yt": "youtube", "shorts": "youtube",
           "meta": ("facebook", "instagram")}


def parse_platforms(text):
    text = (text or "").lower()
    if not text.strip() or "all" in text or "sve" in text:
        return set(PLATFORMS)
    out = set()
    for word in re.findall(r"[a-z]+", text):
        hit = ALIASES.get(word)
        if isinstance(hit, tuple):
            out.update(hit)
        elif hit:
            out.add(hit)
    return out or set(PLATFORMS)


def _tracker_rows(channel, today):
    conf = store.channels()[channel]
    rows = []
    for v in store.tracker().get("videos", []):
        if v.get("profile") not in conf["tracker_profiles"] or v.get("status") != "scheduled":
            continue
        slot = store.parse_slot(v.get("scheduled"))
        if not slot or slot.date() < today:
            continue
        if v.get("autopilot_platforms"):
            plats = set(v["autopilot_platforms"]) | {"tiktok"}
        else:
            plats = parse_platforms(v.get("platforms"))
        rows.append((slot.date(), v["id"], plats))
    return rows


def _raspored_rows(channel, today):
    rows = []
    for rel in CHANNELS[channel]["raspored"]:
        path = store.ROOT / rel
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            m = re.match(r"(\d{4}-\d{2}-\d{2})", cells[0]) if cells else None
            if not m:
                continue
            d = date.fromisoformat(m.group(1))
            if d < today:
                continue
            name = cells[2] if len(cells) > 2 else ""
            plats = parse_platforms(cells[3] if len(cells) > 3 else "")
            rows.append((d, name, plats))
    return rows


def _youtube_dates(channel, today):
    from .publishers import youtube
    tok, _ = youtube._access_token(channel)
    h = {"Authorization": f"Bearer {tok}"}
    ch = requests.get(YT + "channels", params={"part": "contentDetails", "mine": "true"}, headers=h, timeout=30).json()
    uploads = ch["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
    items = requests.get(YT + "playlistItems", params={"part": "contentDetails", "playlistId": uploads,
                                                        "maxResults": 50}, headers=h, timeout=30).json()
    ids = [i["contentDetails"]["videoId"] for i in items.get("items", [])]
    out = []
    if ids:
        vids = requests.get(YT + "videos", params={"part": "status", "id": ",".join(ids)}, headers=h,
                            timeout=30).json()
        for v in vids.get("items", []):
            at = v["status"].get("publishAt")
            if v["status"].get("privacyStatus") != "public" and at:
                d = datetime.fromisoformat(at.replace("Z", "+00:00")).astimezone(store.TZ).date()
                if d >= today:
                    out.append(d)
    return out


def _facebook_dates(channel, today):
    a = store.account(f"meta:{channel}")
    if not a:
        return []
    r = requests.get(G + a["page_id"] + "/scheduled_posts",
                     params={"fields": "scheduled_publish_time", "access_token": a["page_token"]}, timeout=30).json()
    if "error" in r:
        raise RuntimeError(r["error"].get("message"))
    out = []
    for i in r.get("data", []):
        d = datetime.fromtimestamp(i["scheduled_publish_time"], timezone.utc).astimezone(store.TZ).date()
        if d >= today:
            out.append(d)
    return out


def check():
    today = store.now_local().date()
    report = {"today": today.isoformat(), "min_days": MIN_DAYS, "channels": {}, "low": [], "errors": []}
    for ch, conf in CHANNELS.items():
        dates = {p: set() for p in PLATFORMS}
        for d, _name, plats in _tracker_rows(ch, today) + _raspored_rows(ch, today):
            for p in plats & {"facebook", "instagram", "tiktok"}:  # YouTube: API only
                dates[p].add(d)
        for p, fn in (("youtube", _youtube_dates), ("facebook", _facebook_dates)):
            try:
                dates[p].update(fn(ch, today))
            except Exception as e:  # noqa: BLE001 - report, don't crash the daily check
                report["errors"].append(f"{conf['label']} {p}: {e}")
        res = {}
        for p in PLATFORMS:
            last = max(dates[p]) if dates[p] else None
            left = (last - today).days if last else 0
            res[p] = {"last": last.isoformat() if last else None, "days_left": left,
                      "scheduled_days": len(dates[p])}
            if left < MIN_DAYS:
                report["low"].append({"profile": conf["label"], "platform": p, "days_left": left,
                                      "last": res[p]["last"]})
        report["channels"][conf["label"]] = res
    return report


def material(report):
    """Days of material per channel (scheduled + finished-unscheduled + approved-unused)."""
    conf = (store.load_json(store.ROOT / "tools" / "autopilot" / "material.json")
            or store.load_json(store.TOOL_DIR / "material.json", {}))
    today = date.fromisoformat(report["today"])
    out, low = {}, []
    vids = store.tracker().get("videos", [])
    for key, c in conf.get("channels", {}).items():
        sched = 0
        rc = report["channels"].get(CHANNELS.get(c.get("runway_channel") or "", {}).get("label", ""), {})
        lasts = [date.fromisoformat(x["last"]) for x in rc.values() if x.get("last")]
        if not lasts:  # channel not in runway report: use tracker slots of its profiles
            for v in vids:
                slot = store.parse_slot(v.get("scheduled"))
                if v.get("profile") in c["tracker_profiles"] and v.get("status") == "scheduled" and slot \
                        and slot.date() >= today:
                    lasts.append(slot.date())
        if lasts:
            sched = max(0, (max(lasts) - today).days)
        ready = sum(1 for v in vids if v.get("profile") in c["tracker_profiles"] and v.get("status") == "ready"
                    and not v.get("scheduled") and v["id"] not in c.get("ignore_ids", [])
                    and v.get("file") and (store.ROOT / v["file"]).exists())
        total = sched + ready + c.get("approved_unused", 0)
        out[c["label"]] = {"scheduled_days": sched, "ready_unscheduled": ready,
                           "approved_unused": c.get("approved_unused", 0), "total_days": total}
        if total < conf.get("min_days", 5):
            low.append({"profile": c["label"], "total_days": total, "ask": c["ask"]})
    return out, low


if __name__ == "__main__":
    r = check()
    r["material"], r["material_low"] = material(r)
    print(json.dumps(r, indent=2, ensure_ascii=False))
