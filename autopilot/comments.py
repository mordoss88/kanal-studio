"""Comment moderation for the Meta pages (Facebook + Instagram).

  python3 -m autopilot comments new            # unseen comments since last run (read-only)
  python3 -m autopilot comments seen ID [ID..] # mark as handled
  python3 -m autopilot comments like ID        # Facebook only (IG has no like API)
  python3 -m autopilot comments reply ID "text" [--ig]
  python3 -m autopilot comments hide ID [--ig] # ONLY with Milos's approval

Rules (Milos, 2026-12-03): like genuine comments, reply only to factual
questions/corrections with short neutral answers, never engage side-picking or
political comments, flag insults to Milos and hide only after his OK.
State: state/comments_seen.json.
"""
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import store

API = "https://graph.facebook.com/v23.0"
PAGES = {"istorija": "meta:istorija", "lovelies": "meta:lovelies",
         # 2026-12-15: Poljo added (weekly picks read its buyer questions). Its FB is the new page
         # (meta:poljo-fb via channels.json meta.fb_account), its IG still sits on meta:poljoprivreda.
         "poljoprivreda": "meta:poljoprivreda"}
STATE = Path(os.environ.get("AUTOPILOT_STATE_DIR", Path(store.TOOL_DIR) / "state")) / "comments_seen.json"


def _tok(page, platform=None):
    """Login for one page: platform "facebook" follows channels.json meta.fb_account (store.meta_account)."""
    return store.meta_account(page, platform) or store.secrets()["accounts"][PAGES[page]]


def _get(token, path, **p):
    p["access_token"] = token
    with urllib.request.urlopen(f"{API}/{path}?" + urllib.parse.urlencode(p), timeout=30) as r:
        return json.load(r)


def _post(token, path, **p):
    p["access_token"] = token
    req = urllib.request.Request(f"{API}/{path}", data=urllib.parse.urlencode(p).encode())
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        return {"error": json.loads(e.read()).get("error", {}).get("message")}


def _seen():
    try:
        return set(json.loads(STATE.read_text()))
    except Exception:
        return set()


def _save(seen):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(sorted(seen)))


def collect(pages=None):
    """All comments on the pages, FB + IG, newest posts first. A page without a login is skipped."""
    rows = []
    for page in pages or PAGES:
        try:
            a, ig = _tok(page, "facebook"), _tok(page)
        except KeyError:
            continue
        T = a["page_token"]
        vids = _get(T, f"{a['page_id']}/videos", fields="id,description,comments.summary(true).limit(0)", limit=100)
        for v in vids.get("data", []):
            if not v.get("comments", {}).get("summary", {}).get("total_count"):
                continue
            cs = _get(T, f"{v['id']}/comments", filter="stream", limit=200,
                      fields="id,message,created_time,like_count,is_hidden,parent{id},from{id}")
            for c in cs.get("data", []):
                own = (c.get("from") or {}).get("id") == a["page_id"]
                rows.append({"page": page, "platform": "facebook", "id": c["id"],
                             "post": (v.get("description") or "")[:70], "text": c.get("message", ""),
                             "time": c["created_time"], "is_reply": bool(c.get("parent")),
                             "hidden": c.get("is_hidden"), "ours": own})
        if not ig.get("ig_user_id"):
            continue
        a = ig
        T = a["page_token"]
        media = _get(T, f"{a['ig_user_id']}/media", fields="id,caption,comments_count", limit=100)
        for m in media.get("data", []):
            if not m.get("comments_count"):
                continue
            cs = _get(T, f"{m['id']}/comments", limit=100,
                      fields="id,username,text,timestamp,hidden,replies{id,username,text,timestamp}")
            for c in cs.get("data", []):
                items = [c] + [dict(r, _reply=True) for r in (c.get("replies") or {}).get("data", [])]
                for x in items:
                    rows.append({"page": page, "platform": "instagram", "id": x["id"],
                                 "post": (m.get("caption") or "")[:70], "text": x.get("text", ""),
                                 "time": x.get("timestamp"), "is_reply": bool(x.get("_reply")),
                                 "hidden": x.get("hidden"), "ours": x.get("username") == a["ig_username"]})
    return rows


def new():
    seen = _seen()
    rows = [r for r in collect() if r["id"] not in seen and not r["ours"]]
    return {"new": rows, "count": len(rows)}


def mark_seen(ids):
    s = _seen() | set(ids)
    _save(s)
    return {"seen_total": len(s)}


def _page_for(cid, ig):
    # Any page token can READ a public FB comment, so "readable" is not enough:
    # on Facebook only the owning page's token gets can_hide=true. Without this,
    # likes/replies/hides on Poljo comments went out with the Istorija token.
    fallback = None
    for page in PAGES:
        try:
            a = _tok(page, "instagram" if ig else "facebook")
            if ig:
                _get(a["page_token"], cid, fields="id")
                return a
            r = _get(a["page_token"], cid, fields="id,can_hide")
            if r.get("can_hide"):
                return a
            fallback = fallback or a
        except (urllib.error.HTTPError, KeyError):
            continue
    if fallback:
        return fallback
    raise SystemExit(f"comment {cid} not found on any page")


def like(cid):
    a = _page_for(cid, False)
    return _post(a["page_token"], f"{cid}/likes")


def reply(cid, text, ig=False):
    a = _page_for(cid, ig)
    return _post(a["page_token"], f"{cid}/replies" if ig else f"{cid}/comments", message=text)


def hide(cid, ig=False):
    a = _page_for(cid, ig)
    return _post(a["page_token"], cid, **({"hide": "true"} if ig else {"is_hidden": "true"}))
