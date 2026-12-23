"""Inbox (direct messages) for the Meta pages: list questions, send an approved reply.

  python3 -m autopilot inbox new [CHANNEL]                     # unanswered messages, JSON (read-only)
  python3 -m autopilot inbox send PLATFORM RECIPIENT "text" --mark MID [MID..]
  python3 -m autopilot inbox skip MID [MID..]                  # handled without a reply
  python3 -m autopilot auth meta-refresh --user-token EAAB... --accounts meta:poljo-fb meta:poljoprivreda

Flow (Milos 2026-12-23): Claude drafts a Serbian answer to each question, Milos approves it with
one tap, only then `inbox send` runs. Nothing here sends on its own. TikTok DMs stay manual.

Meta rules: a reply is allowed only within 24 h of the person's last message (messaging_type
RESPONSE); `new` drops older conversations and shows hours left. Needs Page tokens with
pages_messaging (Facebook) and instagram_manage_messages (Instagram, plus "Allow access to
messages" switched on in the Instagram app). Standard Access is enough for our own Pages.

PRIVACY: messages come from strangers. Their text and names are printed only; never commit them,
never write them to data/ or a public page. The state file keeps message ids only, in the running
copy's state dir (state/ is gitignored).
"""
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from . import store

API = "https://graph.facebook.com/v23.0"
WINDOW_H = 24
STATE = Path(os.environ.get("AUTOPILOT_STATE_DIR", Path(store.TOOL_DIR) / "state")) / "inbox_seen.json"
DEFAULT_CHANNELS = ["poljoprivreda"]


def _get(token, path, **p):
    p["access_token"] = token
    with urllib.request.urlopen(f"{API}/{path}?" + urllib.parse.urlencode(p), timeout=30) as r:
        return json.load(r)


def _post_json(token, path, body):
    req = urllib.request.Request(f"{API}/{path}?access_token={urllib.parse.quote(token)}",
                                 data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return {"error": json.loads(e.read()).get("error", {}).get("message")}
        except ValueError:
            return {"error": f"HTTP {e.code}"}


def _seen():
    try:
        return set(json.loads(STATE.read_text()))
    except Exception:
        return set()


def _save(seen):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(sorted(seen)))


def _when(s):
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S%z")


def _logins(channel):
    """(platform, page_id, page_token, own ids) per inbox. FB = the channel's Facebook Page
    (meta.fb_account), IG = the Page the Instagram account is linked to (may be another Page)."""
    out = []
    fb, ig = store.meta_account(channel, "facebook"), store.meta_account(channel)
    if fb:
        out.append(("facebook", fb["page_id"], fb["page_token"], {fb["page_id"]}))
    if ig and ig.get("ig_user_id"):
        out.append(("instagram", ig["page_id"], ig["page_token"], {ig["ig_user_id"], ig["page_id"]}))
    return out


def pending(convs, own_ids, seen, now, platform):
    """Conversations whose newest messages are from the other person, not handled, still in the window.
    convs = Graph `conversations` data with messages{id,message,from,created_time} newest first."""
    rows = []
    for c in convs:
        msgs = (c.get("messages") or {}).get("data", [])
        theirs = []
        for m in msgs:                       # newest first: stop at our own last reply
            if (m.get("from") or {}).get("id") in own_ids:
                break
            theirs.append(m)
        if not theirs:
            continue
        newest = theirs[0]
        if all(m["id"] in seen for m in theirs):
            continue
        age_h = (now - _when(newest["created_time"])).total_seconds() / 3600
        if age_h >= WINDOW_H:
            continue
        who = newest.get("from") or {}
        rows.append({
            "platform": platform, "conversation": c.get("id"),
            "recipient": who.get("id"), "name": who.get("name") or who.get("username"),
            "messages": [m.get("message") or "(attachment)" for m in reversed(theirs)],
            "mids": [m["id"] for m in theirs],
            "hours_left": round(WINDOW_H - age_h, 1)})
    return rows


def new(channels=None, now=None):
    now = now or datetime.now(timezone.utc)
    seen, rows, errors = _seen(), [], []
    for ch in channels or DEFAULT_CHANNELS:
        for platform, page_id, token, own in _logins(ch):
            try:
                d = _get(token, f"{page_id}/conversations",
                         platform="messenger" if platform == "facebook" else "instagram",
                         fields="id,updated_time,messages.limit(10){id,message,from,created_time}", limit=25)
            except urllib.error.HTTPError as e:
                errors.append({"channel": ch, "platform": platform,
                               "error": json.loads(e.read() or b"{}").get("error", {}).get("message")})
                continue
            for r in pending(d.get("data", []), own, seen, now, platform):
                rows.append({"channel": ch, **r})
    rows.sort(key=lambda r: r["hours_left"])
    return {"pending": rows, "errors": errors}


def mark(mids):
    s = _seen()
    s.update(mids)
    _save(s)
    return {"marked": len(mids)}


def send(channel, platform, recipient, text, mids=()):
    """Send one approved reply. Only call after Milos approved this exact text."""
    if not text.strip():
        raise SystemExit("Empty reply")
    logins = {p: (pid, tok) for p, pid, tok, _ in _logins(channel)}
    if platform not in logins:
        raise SystemExit(f"No {platform} login for {channel}")
    page_id, token = logins[platform]
    r = _post_json(token, f"{page_id}/messages", {
        "recipient": {"id": recipient}, "messaging_type": "RESPONSE", "message": {"text": text}})
    if "error" not in r and mids:
        mark(list(mids))
    return r


# ---------- token refresh with the messaging permissions ----------

def _scopes(token):
    d = _get(token, "debug_token", input_token=token).get("data", {})
    return set(d.get("scopes", []))


def refresh_tokens(user_token, keys):
    """Swap the page_token of the named saved logins for one made from a new Graph Explorer token,
    matched by page_id. Every other field (ig_user_id etc.) stays. Refuses a token that would lose
    a permission the old one had."""
    import requests
    from .publishers.meta import GRAPH, _check
    app_id, secret = store.app_cred("META_APP_ID"), store.app_cred("META_APP_SECRET")
    long = _check(requests.get(f"{GRAPH}/oauth/access_token", params={
        "grant_type": "fb_exchange_token", "client_id": app_id,
        "client_secret": secret, "fb_exchange_token": user_token}))["access_token"]
    pages = {p["id"]: p for p in _check(requests.get(f"{GRAPH}/me/accounts", params={
        "access_token": long, "fields": "id,name,access_token", "limit": 100}))["data"]}
    out = {}
    for key in keys:
        old = store.account(key)
        if not old or old.get("page_id") not in pages:
            out[key] = "skipped: no saved login or Page not in this token"
            continue
        tok = pages[old["page_id"]]["access_token"]
        lost = _scopes(old["page_token"]) - _scopes(tok)
        if lost:
            out[key] = f"refused: new token lacks {sorted(lost)}"
            continue
        store.save_account(key, {**{k: v for k, v in old.items() if k != "saved_at"}, "page_token": tok})
        out[key] = "updated: " + ", ".join(sorted(_scopes(tok) & {"pages_messaging", "instagram_manage_messages"}) or ["no messaging scope!"])
    return out
