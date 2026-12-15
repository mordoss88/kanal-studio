"""Instagram Reels + Facebook Page Reels through the official Graph API.

Docs (checked 2026-12-01):
- IG: developers.facebook.com/docs/instagram-platform/content-publishing/
  (container media_type=REELS, upload_type=resumable -> rupload -> poll
  status_code -> media_publish; is_ai_generated on the container; 50 posts/24 h)
- FB: developers.facebook.com/docs/video-api/guides/reels-publishing/
  (video_reels start -> rupload -> finish with video_state PUBLISHED or
  SCHEDULED + scheduled_publish_time 10 min..29 days ahead; is_ai_generated)

Works with a Meta app in development mode for accounts whose owner is an
admin/developer of the app, so no app review is needed for our own channels.
"""
import os
import re
import time
from datetime import datetime, timezone

import requests

from .. import store

API = "v27.0"
GRAPH = f"https://graph.facebook.com/{API}"
RUPLOAD = "https://rupload.facebook.com"


def _check(r):
    try:
        data = r.json()
    except ValueError:
        r.raise_for_status()
        raise
    if r.status_code >= 400 or "error" in data:
        raise RuntimeError(f"Meta API error {r.status_code}: {data.get('error', data)}")
    return data


# ---------- auth ----------

def auth(user_token, only=None):
    """Exchange a short-lived user token (Graph API Explorer) for never-expiring
    Page tokens, and store page id, page token and IG user id per channel.
    only = a channel name: link just that channel and leave every other saved token alone
    (2026-12-15: a full run would overwrite meta:poljoprivreda, whose IG still sits on the old page)."""
    app_id, secret = store.app_cred("META_APP_ID"), store.app_cred("META_APP_SECRET")
    long = _check(requests.get(f"{GRAPH}/oauth/access_token", params={
        "grant_type": "fb_exchange_token", "client_id": app_id,
        "client_secret": secret, "fb_exchange_token": user_token}))["access_token"]
    pages = _check(requests.get(f"{GRAPH}/me/accounts", params={
        "access_token": long, "fields": "id,name,access_token,instagram_business_account{id,username}",
        "limit": 100}))["data"]
    found = []
    for name, ch in store.channels().items():
        if only and name != only:
            continue
        m = ch.get("meta", {})
        wants = [n.strip().lower() for n in [m.get("page_name")] + m.get("page_aliases", []) if n]
        for p in pages:
            if p["name"].strip().lower() in wants or (m.get("page_id") and p["id"] == m["page_id"]):
                ig = p.get("instagram_business_account") or {}
                store.save_account(f"meta:{name}", {
                    "page_id": p["id"], "page_name": p["name"], "page_token": p["access_token"],
                    "ig_user_id": ig.get("id"), "ig_username": ig.get("username")})
                found.append(f"{name}: page '{p['name']}' ({p['id']}), IG @{ig.get('username')}")
    others = [p["name"] for p in pages]
    return found, others


def _acct(channel, platform=None):
    a = store.meta_account(channel, platform)
    if not a:
        raise SystemExit(f"No Meta token for '{channel}'. Run: autopilot auth meta --user-token ...")
    return a


def _guard_name(channel, a):
    """Refuse to post while the live Page name differs from channels.json meta.page_name (only if require_name)."""
    m = store.channels().get(channel, {}).get("meta", {})
    if not m.get("require_name"):
        return
    if m.get("page_id") and a.get("page_id") != m["page_id"]:
        return   # token borrowed via meta.fb_account: that channel's own config guards its Page
    live = _check(requests.get(f"{GRAPH}/{a['page_id']}", params={"access_token": a["page_token"], "fields": "name"}))["name"]
    ok = [n.strip().lower() for n in [m["page_name"]] + m.get("page_aliases", []) if n]
    if live.strip().lower() not in ok:
        raise RuntimeError(f"Page name is still '{live}', expected '{m['page_name']}': not posting (rename not confirmed)")


def _rupload(url, token, path):
    size = os.path.getsize(path)
    # Instagram rupload is flaky (2026-12-05): success ~50% with Content-Type video/mp4; see retry loop in post_instagram
    with open(path, "rb") as f:
        body = f.read()
    r = requests.post(url, data=body, timeout=600, headers={
        "Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size),
        "Content-Type": "video/mp4"})
    return _check(r)


def _norm(text):
    return " ".join((text or "").split())[:80].lower()


def find_recent(channel, platform, caption, hours=36):
    """Duplicate guard (2026-12-07): a post that 'failed' can still go live (Sveti Sava ended up twice on FB).
    Before posting or retrying, look for a recent post on the page/account with the same caption start."""
    a = _acct(channel, platform)
    tok, want = a["page_token"], _norm(caption)
    if not want:
        return None
    cutoff = time.time() - hours * 3600
    if platform == "instagram":
        rows = _check(requests.get(f"{GRAPH}/{a['ig_user_id']}/media", params={
            "access_token": tok, "fields": "id,caption,timestamp,permalink", "limit": 10})).get("data", [])
        text, url = "caption", "permalink"
    else:
        rows = _check(requests.get(f"{GRAPH}/{a['page_id']}/video_reels", params={
            "access_token": tok, "fields": "id,description,created_time,permalink_url", "limit": 10})).get("data", [])
        text, url = "description", "permalink_url"
    for r in rows:
        ts = r.get("timestamp") or r.get("created_time") or ""
        try:
            t = datetime.strptime(ts[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            continue
        if t >= cutoff and _norm(r.get(text)) == want:
            link = r.get(url) or ""
            if link.startswith("/"):
                link = "https://www.facebook.com" + link
            return {"status": "published", "id": r["id"], "url": link, "note": "found already live (duplicate guard)"}
    return None


# ---------- Instagram ----------

def ig_spec_copy(video_path):
    """2026-12-08: re-encode to a plain Reels profile before the IG upload (H.264 High yuv420p 30 fps,
    AAC 128k 48 kHz stereo, faststart). Community reports tie rupload ProcessingFailedError to files outside
    spec (audio >128 kbps etc.). Returns the original path if ffmpeg is missing or fails."""
    import shutil, subprocess, tempfile
    from pathlib import Path
    if not shutil.which("ffmpeg"):
        return video_path
    out = Path(tempfile.gettempdir()) / f"igspec-{Path(video_path).stem}.mp4"
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(video_path), "-map", "0:v:0", "-map", "0:a:0?",
           "-c:v", "libx264", "-profile:v", "high", "-pix_fmt", "yuv420p", "-r", "30",
           "-preset", "medium", "-crf", "20", "-maxrate", "8M", "-bufsize", "16M",
           "-vf", "scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2",
           "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(out)]
    try:
        subprocess.run(cmd, check=True, timeout=600)
        return out
    except Exception as e:
        print(f"[instagram] re-encode failed ({e}), uploading the original")
        return video_path


# 2026-12-13: the loop had 5 tries, not the 8 that the comment in post_instagram says. On 13 Dec three post
# runs failed after 5 tries with ProcessingFailedError, and the next run 15 min later published the same reels.
# 8 tries with waits of 15, 30 ... 105 s give ~7 min of waits; post.yml allows 60 min.
IG_UPLOAD_TRIES = 8


def post_instagram(channel, video_path, caption, dry_run=False):
    a = _acct(channel)
    if not a.get("ig_user_id"):
        raise SystemExit(f"Page of '{channel}' has no linked Instagram professional account")
    if dry_run:
        return {"status": "dry-run", "account": a.get("ig_username")}
    _guard_name(channel, a)
    tok, ig = a["page_token"], a["ig_user_id"]
    # 2026-12-05: Instagram's rupload is flaky (400 ProcessingFailedError for ~half of uploads, any Content-Type);
    # a fresh container + retry works. 2026-12-07: 5 quick tries all failed once, so 8 tries with growing waits (~7 min max).
    found = find_recent(channel, "instagram", caption)
    if found:
        return found
    video_path = ig_spec_copy(video_path)
    cid, last = None, None
    for attempt in range(IG_UPLOAD_TRIES):
        if attempt and (found := find_recent(channel, "instagram", caption)):
            return found
        c = _check(requests.post(f"{GRAPH}/{ig}/media", data={
            "access_token": tok, "media_type": "REELS", "upload_type": "resumable",
            "caption": caption, "share_to_feed": "true",
            "is_ai_generated": "true"}))
        try:
            _rupload(c.get("uri") or f"{RUPLOAD}/ig-api-upload/{API}/{c['id']}", tok, video_path)
            cid = c["id"]
            break
        except RuntimeError as e:
            last = e
            if attempt + 1 < IG_UPLOAD_TRIES:
                print(f"[instagram] upload attempt {attempt + 1} failed, retrying")
                time.sleep(15 * (attempt + 1))
    if not cid:
        raise RuntimeError(f"Instagram upload failed after {IG_UPLOAD_TRIES} attempts: {last}")
    for _ in range(120):  # up to ~10 min of processing
        try:
            st = _check(requests.get(f"{GRAPH}/{cid}", params={
                "access_token": tok, "fields": "status_code,status"}))
        except RuntimeError as e:   # (#4) app limit is transient on container polls (2026-12-05): wait and retry
            if "(#4)" not in str(e):
                raise
            time.sleep(30)
            continue
        if st.get("status_code") == "FINISHED":
            break
        if st.get("status_code") in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram processing failed: {st}")
        time.sleep(15)
    else:
        raise RuntimeError("Instagram processing timed out")
    mid = _check(requests.post(f"{GRAPH}/{ig}/media_publish", data={
        "access_token": tok, "creation_id": cid}))["id"]
    link = _check(requests.get(f"{GRAPH}/{mid}", params={
        "access_token": tok, "fields": "permalink"})).get("permalink")
    return {"status": "published", "id": mid, "url": link}


# ---------- Facebook Page ----------

_URL = re.compile(r"https?://\S+|\b(?:youtu\.be|youtube\.com|tiktok\.com|instagram\.com)/\S*", re.I)


def fb_clean_caption(caption):
    """Drop external links from Facebook captions (2026-12-14): Meta cuts reach for reels that link off-platform.
    A line that is only a lead-in to a link ("...: https://...") keeps its text without the colon."""
    out = []
    for line in (caption or "").splitlines():
        if _URL.search(line):
            line = _URL.sub("", line).rstrip(" :-–—").rstrip()
            if not line:
                continue
        out.append(line)
    return "\n".join(out).strip()

def post_facebook(channel, video_path, caption, publish_at=None, dry_run=False):
    a = _acct(channel, "facebook")
    if dry_run:
        return {"status": "dry-run", "account": a.get("page_name"),
                "scheduled_for": publish_at.isoformat() if publish_at else None}
    _guard_name(channel, a)
    caption = fb_clean_caption(caption)
    tok, page = a["page_token"], a["page_id"]
    if not publish_at:
        found = find_recent(channel, "facebook", caption)
        if found:
            return found
    start = _check(requests.post(f"{GRAPH}/{page}/video_reels", data={
        "access_token": tok, "upload_phase": "start"}))
    vid = start["video_id"]
    _rupload(start.get("upload_url") or f"{RUPLOAD}/video-upload/{API}/{vid}", tok, video_path)
    fin = {"access_token": tok, "upload_phase": "finish", "video_id": vid,
           "description": caption, "is_ai_generated": "true"}
    if publish_at:
        fin.update(video_state="SCHEDULED", scheduled_publish_time=str(int(publish_at.timestamp())))
    else:
        fin["video_state"] = "PUBLISHED"
    _check(requests.post(f"{GRAPH}/{page}/video_reels", data=fin))
    return {"status": "scheduled" if publish_at else "published", "id": vid,
            "url": f"https://www.facebook.com/reel/{vid}",
            "scheduled_for": publish_at.isoformat() if publish_at else None}


def delete_facebook(channel, video_id):
    """Delete a Page reel/video (2026-12-14: repost flopped reels made while the app was unpublished).
    Returns "deleted", or "gone" when Facebook says it no longer exists."""
    a = _acct(channel, "facebook")
    r = requests.delete(f"{GRAPH}/{video_id}", params={"access_token": a["page_token"]}, timeout=60)
    if r.ok:
        return "deleted"
    if "does not exist" in r.text or '"code":100' in r.text.replace(" ", ""):
        return "gone"
    raise RuntimeError(f"Facebook delete {video_id} failed: {r.status_code} {r.text[:200]}")


# ---------- Facebook photo posts (reminders, stills; added 2026-12-04) ----------

def post_facebook_photo(channel, image_path, message, publish_at=None, dry_run=False):
    """DISABLED (Milos, 2026-12-07): the Graph API cannot set an AI label on photos, and unlabeled
    AI images got Kiki Tells two Facebook violations. No AI-image photo posts via API on any channel."""
    raise SystemExit("AI-image photo posts via API are disabled: Facebook can't label photos (2026-12-07 rule)")


def _post_facebook_photo_disabled(channel, image_path, message, publish_at=None, dry_run=False):
    a = _acct(channel, "facebook")
    if dry_run:
        return {"status": "dry-run", "account": a.get("page_name"),
                "scheduled_for": publish_at.isoformat() if publish_at else None}
    _guard_name(channel, a)
    if "ai-generated" not in message.lower():
        message = message.rstrip() + "\n\n(AI-generated image)"
    data = {"access_token": a["page_token"], "message": message}
    if publish_at:
        data.update(published="false", scheduled_publish_time=str(int(publish_at.timestamp())))
    with open(image_path, "rb") as f:
        r = _check(requests.post(f"{GRAPH}/{a['page_id']}/photos", data=data,
                                 files={"source": (os.path.basename(image_path), f, "image/jpeg")}, timeout=300))
    pid = r.get("post_id") or f"{a['page_id']}_{r['id']}"
    return {"status": "scheduled" if publish_at else "published", "id": r["id"], "post_id": pid,
            "url": f"https://www.facebook.com/{pid}",
            "scheduled_for": publish_at.isoformat() if publish_at else None}


# ---------- first comment (growth plan 2026-12-15) ----------

def first_comment_text(v, ch):
    """The question to put under a fresh reel, or None. v["first_comment"] (text, or False to skip)
    wins; otherwise one of channels.json first_comment questions, picked by video id so a retry
    picks the same one."""
    own = v.get("first_comment")
    if own is False:
        return None
    if isinstance(own, str) and own.strip():
        return own.strip()
    pool = ch.get("first_comment") or []
    if isinstance(pool, dict):   # {"keyword|keyword": [...], "*": [...]}: first keyword found in title/caption wins
        hay = (str(v.get("title", "")) + " " + str(v.get("caption", ""))).lower()
        pool = next((q for k, q in pool.items() if k != "*" and any(w in hay for w in k.lower().split("|"))),
                    pool.get("*") or [])
    if not pool:
        return None
    import hashlib
    return pool[int(hashlib.sha1(v["id"].encode()).hexdigest(), 16) % len(pool)]


def first_comment(channel, platform, media_id, text):
    """Comment `text` as the page/account under a reel we just published. Skips when the account
    already commented there (a retried run). Never raises: returns a small result dict."""
    try:
        a = _acct(channel, platform)
        tok = a["page_token"]
        if platform == "instagram":
            have = _check(requests.get(f"{GRAPH}/{media_id}/comments", params={
                "access_token": tok, "fields": "username", "limit": 50})).get("data", [])
            if any(c.get("username") == a.get("ig_username") for c in have):
                return {"status": "skipped", "reason": "already commented"}
            r = _check(requests.post(f"{GRAPH}/{media_id}/comments", data={"access_token": tok, "message": text}))
        else:
            have = _check(requests.get(f"{GRAPH}/{media_id}/comments", params={
                "access_token": tok, "fields": "from", "limit": 50})).get("data", [])
            if any((c.get("from") or {}).get("id") == a["page_id"] for c in have):
                return {"status": "skipped", "reason": "already commented"}
            r = _check(requests.post(f"{GRAPH}/{media_id}/comments", data={"access_token": tok, "message": text}))
        return {"status": "posted", "id": r.get("id"), "text": text}
    except (Exception, SystemExit) as e:  # noqa: BLE001  a comment must never fail the post
        return {"status": "error", "error": f"{type(e).__name__}: {e}"[:300]}
