"""What each video cost to make (Milos 2026-12-18: "add cost to make video on each card").

A video's own "cost" field is exact; otherwise costs.json rules give an estimate. The dashboard
shows it on Planned cards and on every posted row (matched by post id or url), and the KPI row sums
it once per video (a recut copy with source_video counts with its source, not twice)."""
import re

from . import store

RULES = store.TOOL_DIR / "costs.json"


def _rules():
    return (store.load_json(RULES, {}) or {}).get("rules") or []


def _fits(rule, v):
    note = ((v.get("note") or "") + " " + (v.get("title") or "")).lower()
    tests = {
        "profile": lambda x: v.get("profile") in x,
        "series_prefix": lambda x: (v.get("series") or "").startswith(x),
        "format": lambda x: v.get("format") == x,
        "id_has": lambda x: x in (v.get("id") or ""),
        "note_has": lambda x: re.search(r"\b" + re.escape(x.lower()) + r"\b", note) is not None,
    }
    keys = [k for k in rule if k in tests]
    return bool(keys) and all(tests[k](rule[k]) for k in keys)


def own(v):
    """The cost written on the video itself: {"usd", "what", "est": False} or None."""
    c = v.get("cost")
    if isinstance(c, (int, float)) and not isinstance(c, bool):
        return {"usd": float(c), "what": "", "est": False}
    if isinstance(c, dict) and isinstance(c.get("usd"), (int, float)):
        return {"usd": float(c["usd"]), "what": c.get("what") or "", "est": False}
    return None


def of(v, by_id=None, rules=None):
    """{"usd", "what", "est", "key"} for video v, or None when nothing is known. key = the video whose
    making it was (the source for a recut copy), so totals count each one once."""
    by_id = by_id or {}
    rules = _rules() if rules is None else rules
    src = by_id.get(v.get("source_video")) if v.get("source_video") else None
    for x in (v, src):
        if x and own(x):
            return {**own(x), "key": x["id"]}
    for x in (src, v):
        if not x:
            continue
        for r in rules:
            if isinstance(r.get("usd"), (int, float)) and _fits(r, x):
                return {"usd": float(r["usd"]), "what": r.get("what") or "", "est": True, "key": x["id"]}
    return None


def _post_keys(v):
    """('platform', post id) and post urls under which video v's posts show in the stats."""
    keys = []
    for p, res in (v.get("publish") or {}).items():
        if not isinstance(res, dict):
            continue
        if res.get("id"):
            keys.append((p, str(res["id"])))
        if res.get("url"):
            keys.append(("url", _url(res["url"])))
    rep = v.get("replaces_fb") or {}
    if isinstance(rep, dict) and rep.get("id"):
        keys.append(("facebook", str(rep["id"])))
    return keys


def _url(u):
    u = re.sub(r"^https?://(www\.|m\.)?", "", (u or "").strip().lower()).rstrip("/")
    return u.replace("youtube.com/watch?v=", "youtube.com/shorts/").replace("youtu.be/", "youtube.com/shorts/")


def find_post(index, p, r):
    """What index ({_post_keys key: value}) holds for the live row r of platform p."""
    return index.get((p, str(r.get("id")))) or (r.get("url") and index.get(("url", _url(r["url"]))))


def attach(out, videos=None, tiktok_live=None):
    """Put "cost" on every posted row in out["channels"] that belongs to a known video, and return
    {video id: cost} for the Planned cards. tiktok_live = {video id: live TikTok row} (TikTok posts
    are matched by caption, since inbox uploads give no post id)."""
    videos = store.tracker()["videos"] if videos is None else videos
    by_id = {v["id"]: v for v in videos}
    rules = _rules()
    costs, index = {}, {}
    for v in videos:
        c = of(v, by_id, rules)
        if not c:
            continue
        costs[v["id"]] = c
        for k in _post_keys(v):
            index.setdefault(k, c)
    for vid, r in (tiktok_live or {}).items():
        if vid in costs and r.get("id"):
            index.setdefault(("tiktok", str(r["id"])), costs[vid])
    for plats in (out.get("channels") or {}).values():
        for p, rows in plats.items():
            for r in rows:
                c = find_post(index, p, r)
                if c:
                    r["cost"] = c
    return costs
