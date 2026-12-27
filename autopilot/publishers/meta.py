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
    want = store.channels().get(channel, {}).get("meta", {}).get("page_id")
    if platform == "facebook" and want and a.get("page_id") != want:
        # 2026-12-16: Facebook only ever goes to the Page in channels.json meta.page_id
        # (old Poljo page 1211224129031170 is retired; IG still uses its token, FB must not).
        raise RuntimeError(f"Facebook token for '{channel}' is Page {a.get('page_id')}, expected {want}: not posting")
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


def ig_small_copy(video_path):
    """2026-12-18: rupload refused every file over ~10 MB with ProcessingFailedError (IMT Moon 21 MB and the
    earlier-good IMT 560 12.8 MB failed again and again; 7 MB and 9 MB copies went through first time).
    Fallback after IG_SMALL_AFTER failed tries: 720p, ~1.2 Mbit/s, so a 75 s reel is about 9 MB."""
    import shutil, subprocess, tempfile
    from pathlib import Path
    if not shutil.which("ffmpeg"):
        return video_path
    out = Path(tempfile.gettempdir()) / f"igsmall-{Path(video_path).stem}.mp4"
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(video_path), "-map", "0:v:0", "-map", "0:a:0?",
           "-c:v", "libx264", "-profile:v", "high", "-pix_fmt", "yuv420p", "-r", "30",
           "-preset", "slow", "-crf", "27", "-maxrate", "1200k", "-bufsize", "2400k",
           "-vf", "scale=720:1280:force_original_aspect_ratio=decrease,pad=720:1280:(ow-iw)/2:(oh-ih)/2",
           "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(out)]
    try:
        subprocess.run(cmd, check=True, timeout=900)
        return out
    except Exception as e:
        print(f"[instagram] small re-encode failed ({e}), keeping the current file")
        return video_path


IG_SMALL_AFTER = 3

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
    original = video_path
    video_path = ig_spec_copy(video_path)
    cid, last = None, None
    for attempt in range(IG_UPLOAD_TRIES):
        if attempt == IG_SMALL_AFTER and os.path.getsize(video_path) > 10_000_000:
            print("[instagram] switching to a small 720p copy (big files fail rupload)")
            video_path = ig_small_copy(original)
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

def caption_question(caption):
    """The call-to-comment question already in a caption: the last line with a "?" that is not a
    hashtag or sources line. Written for this exact video, so it always fits (2026-12-27)."""
    for line in reversed(str(caption or "").splitlines()):
        t = line.strip()
        if "?" not in t or t.startswith("#") or t.lower().startswith(("izvor", "podaci", "3d model", "source")):
            continue
        if len(t) > 200:
            continue
        return t if "👇" in t else t + " 👇"
    return None


def first_comment_text(v, ch):
    """The question to put under a fresh reel, or None. v["first_comment"] (text, or False to skip)
    wins; then, where the channel sets first_comment_from_caption, the caption's own question;
    otherwise one of channels.json first_comment questions, picked by video id so a retry
    picks the same one.
    2026-12-27: keyword pools matched inside words ("tomo" in "automobil"), so the Yugo video got a
    tractor-price question. Keywords now match whole words only."""
    own = v.get("first_comment")
    if own is False:
        return None
    if isinstance(own, str) and own.strip():
        return own.strip()
    if ch.get("first_comment_from_caption"):
        q = caption_question(v.get("caption"))
        if q:
            return q
    pool = ch.get("first_comment") or []
    if isinstance(pool, dict):   # {"keyword|keyword": [...], "*": [...]}: first keyword found in title/caption wins
        import re
        hay = (str(v.get("title", "")) + " " + str(v.get("caption", ""))).lower()
        words = set(re.findall(r"\w+", hay))
        pool = next((q for k, q in pool.items() if k != "*" and any(w in words for w in k.lower().split("|"))),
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


# ---------- Stories (added 2026-12-15, Milos OK) ----------
# Every new reel also goes to the IG and FB Story of the same account, so followers who missed it
# in the feed still see it. The API can't "share a reel to story" like the app does, so the video
# itself is posted as a story (max 60 s on both, 9:16).
# - FB: /{page}/video_stories start -> rupload -> finish with is_ai_generated=true
#   (developers.facebook.com/documentation/video-api/page-stories-api, checked 2026-12-15).
# - IG: container media_type=STORIES + is_ai_generated=true -> rupload -> media_publish. Meta documents
#   is_ai_generated on /{ig-user-id}/media (changelog 2026-06-22) but not per media type, so after
#   publishing we read the flag back and DELETE the story if the label did not stick (AI label rule).

STORY_MAX_S = 59.5
# 2026-12-23: 14 of 26 IG stories since Dec 16 failed with ProcessingFailedError. The story copy is 18-59 MB
# (1080p, crf 20) and only reels had the small 720p fallback (4-9 MB). Stories now get it too.
IG_STORY_TRIES = 6
IG_STORY_SMALL_AFTER = 2


def _duration(path):
    import subprocess
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                              str(path)], capture_output=True, text=True, timeout=60).stdout.strip()
        return float(out)
    except Exception:
        return None


def story_copy(video_path):
    """Story spec copy: 1080x1920 30 fps H.264 (2 s closed GOP), AAC 128k 48 kHz stereo, at most 59.5 s
    (longer videos are cut with a short fade at the end). Returns (path, was_cut)."""
    import shutil, subprocess, tempfile
    from pathlib import Path
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg missing: can't make the story copy")
    dur = _duration(video_path) or STORY_MAX_S
    cut = dur > 60
    end = STORY_MAX_S if cut else dur
    vf = "scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2,fps=30"
    af = "aresample=48000"
    if cut:
        vf += f",fade=t=out:st={end - 0.6:.2f}:d=0.6"
        af += f",afade=t=out:st={end - 0.6:.2f}:d=0.6"
    out = Path(tempfile.gettempdir()) / f"story-{Path(video_path).stem}.mp4"
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(video_path), "-t", f"{end:.2f}",
           "-map", "0:v:0", "-map", "0:a:0?", "-vf", vf, "-af", af,
           "-c:v", "libx264", "-profile:v", "high", "-pix_fmt", "yuv420p", "-preset", "medium", "-crf", "20",
           "-x264-params", "keyint=60:min-keyint=60:scenecut=0",
           "-c:a", "aac", "-b:a", "128k", "-ac", "2", "-movflags", "+faststart", str(out)]
    subprocess.run(cmd, check=True, timeout=600)
    return out, cut


def post_facebook_story(channel, video_path, dry_run=False):
    a = _acct(channel, "facebook")
    if dry_run:
        return {"status": "dry-run", "account": a.get("page_name")}
    _guard_name(channel, a)
    tok, page = a["page_token"], a["page_id"]
    start = _check(requests.post(f"{GRAPH}/{page}/video_stories", data={
        "access_token": tok, "upload_phase": "start"}))
    vid = start["video_id"]
    _rupload(start.get("upload_url") or f"{RUPLOAD}/video-upload/{API}/{vid}", tok, video_path)
    fin = _check(requests.post(f"{GRAPH}/{page}/video_stories", data={
        "access_token": tok, "upload_phase": "finish", "video_id": vid, "is_ai_generated": "true"}))
    out = {"status": "published", "id": vid, "post_id": fin.get("post_id"),
           "url": f"https://www.facebook.com/stories/{page}"}
    # 2026-12-16: an API video story also shows as a video post on the Page timeline (Milos: Stories yes,
    # timeline no). Unpublishing the story video right away keeps it off the timeline (confirmed by Milos 2026-12-16).
    try:
        r = requests.post(f"{GRAPH}/{vid}", data={"access_token": tok, "published": "false"}, timeout=60)
        out["timeline_unpublish"] = f"{r.status_code} {r.text[:120]}"
    except Exception as e:  # noqa: BLE001
        out["timeline_unpublish"] = f"failed: {e}"
    return out


def delete_instagram(channel, media_id):
    a = _acct(channel)
    r = requests.delete(f"{GRAPH}/{media_id}", params={"access_token": a["page_token"]}, timeout=60)
    return "deleted" if r.ok else f"delete failed: {r.status_code} {r.text[:150]}"


def post_instagram_story(channel, video_path, dry_run=False):
    a = _acct(channel)
    if not a.get("ig_user_id"):
        raise SystemExit(f"Page of '{channel}' has no linked Instagram professional account")
    if dry_run:
        return {"status": "dry-run", "account": a.get("ig_username")}
    _guard_name(channel, a)
    tok, ig = a["page_token"], a["ig_user_id"]
    cid, last = None, None
    for attempt in range(IG_STORY_TRIES):   # same flaky rupload as reels (see post_instagram)
        if attempt == IG_STORY_SMALL_AFTER:
            print("[instagram] story: switching to a small 720p copy")
            video_path = ig_small_copy(video_path)
        c = _check(requests.post(f"{GRAPH}/{ig}/media", data={
            "access_token": tok, "media_type": "STORIES", "upload_type": "resumable",
            "is_ai_generated": "true"}))
        try:
            _rupload(c.get("uri") or f"{RUPLOAD}/ig-api-upload/{API}/{c['id']}", tok, video_path)
            cid = c["id"]
            break
        except RuntimeError as e:
            last = e
            if attempt + 1 < IG_STORY_TRIES:
                print(f"[instagram] story upload attempt {attempt + 1} failed, retrying")
                time.sleep(15 * (attempt + 1))
    if not cid:
        raise RuntimeError(f"Instagram story upload failed after {IG_STORY_TRIES} attempts: {last}")
    for _ in range(80):
        try:
            st = _check(requests.get(f"{GRAPH}/{cid}", params={"access_token": tok, "fields": "status_code"}))
        except RuntimeError as e:
            if "(#4)" not in str(e):
                raise
            time.sleep(30)
            continue
        if st.get("status_code") == "FINISHED":
            break
        if st.get("status_code") in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram story processing failed: {st}")
        time.sleep(15)
    else:
        raise RuntimeError("Instagram story processing timed out")
    mid = _check(requests.post(f"{GRAPH}/{ig}/media_publish", data={
        "access_token": tok, "creation_id": cid}))["id"]
    info = _check(requests.get(f"{GRAPH}/{mid}", params={
        "access_token": tok, "fields": "is_ai_generated,permalink"}))
    if info.get("is_ai_generated") is not True:
        gone = delete_instagram(channel, mid)
        raise RuntimeError(f"Instagram story {mid} came out WITHOUT the AI label "
                           f"(is_ai_generated={info.get('is_ai_generated')!r}); {gone}. Turn IG stories off.")
    return {"status": "published", "id": mid, "url": info.get("permalink")}


# ---------- Facebook engagement posts (question posts, added 2026-12-15) ----------
# 2-3 a week on Istorija and Poljo: one picture + a two-sided question, answers in the comments.
# The Graph API can't put an AI label on photos (2026-12-07 violations), so only images that are NOT
# AI-made go up this way: real photos (archive, Wikimedia Commons, Milos's own) or our own Blender
# renders of non-AI models. AI images stay banned (post_facebook_photo). No API polls: Meta dropped them.
NON_AI_IMAGES = {"real-photo", "own-render"}


def find_recent_feed(channel, message, hours=36):
    a = _acct(channel, "facebook")
    want = _norm(message)
    rows = _check(requests.get(f"{GRAPH}/{a['page_id']}/posts", params={
        "access_token": a["page_token"], "fields": "id,message,created_time,permalink_url", "limit": 15})).get("data", [])
    cutoff = time.time() - hours * 3600
    for r in rows:
        try:
            t = datetime.strptime(r["created_time"][:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
        except (KeyError, ValueError):
            continue
        if t >= cutoff and _norm(r.get("message")) == want:
            return {"status": "published", "id": r["id"], "url": r.get("permalink_url"),
                    "note": "found already live (duplicate guard)"}
    return None


def post_facebook_feed(channel, message, image_path=None, image_kind=None, dry_run=False):
    """Live page post (never API-scheduled: scheduled posts got no reach, 2026-12-13)."""
    if image_path and image_kind not in NON_AI_IMAGES:
        raise SystemExit(f"image_kind must be one of {sorted(NON_AI_IMAGES)}: AI images can't be labeled via the API")
    message = fb_clean_caption(message)
    a = _acct(channel, "facebook")
    if dry_run:
        return {"status": "dry-run", "account": a.get("page_name"), "image": str(image_path or "")}
    _guard_name(channel, a)
    found = find_recent_feed(channel, message)
    if found:
        return found
    tok, page = a["page_token"], a["page_id"]
    if image_path:
        with open(image_path, "rb") as f:
            r = _check(requests.post(f"{GRAPH}/{page}/photos", data={"access_token": tok, "message": message},
                                     files={"source": (os.path.basename(image_path), f, "image/jpeg")}, timeout=300))
        pid = r.get("post_id") or f"{page}_{r['id']}"
    else:
        pid = _check(requests.post(f"{GRAPH}/{page}/feed", data={"access_token": tok, "message": message}))["id"]
    return {"status": "published", "id": pid, "url": f"https://www.facebook.com/{pid}"}
