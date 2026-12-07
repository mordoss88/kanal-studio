"""TikTok through the official Content Posting API, Upload (inbox) mode.

Docs (checked 2026-12-01):
- developers.tiktok.com/doc/content-posting-api-reference-upload-video
  POST /v2/post/publish/inbox/video/init/ (scope video.upload), then PUT the
  file to upload_url. The video lands in the creator's TikTok inbox; they tap
  the notification, paste the caption, set the AI label and post. The API takes
  no caption in this mode. Max 5 pending shares per 24 h; 6 init calls/min.
- content-posting-api-media-transfer-guide: chunks 5-64 MB (last up to 128 MB),
  files under 5 MB in one piece, total_chunk_count = floor(size / chunk_size).
- oauth-user-access-token-management: access token ~24 h (expires_in), refresh
  token up to 365 days; a refresh can rotate the refresh token (always store the
  new one). The access token is cached with its expiry so most runs don't refresh.
- tiktok-api-v2-video-list (checked 2026-12-07): POST /v2/video/list/?fields=...
  (scope video.list), max 20 per page, cursor/has_more. /v2/user/info/ gives
  follower_count with scope user.info.stats.

Why inbox and not Direct Post: unaudited apps can only Direct Post as private
(SELF_ONLY). Once the app passes TikTok's audit, add Direct Post here.

Stitch/Duet/Comments (Milos 2026-12-02: Stitch was OFF on every scheduled post):
inbox mode has no API field for them, they are set in the app editor and default
to the account setting (Settings and privacy > Privacy > Stitch / Duet = Everyone).
Any Direct Post code must send POST_INFO_INTERACTIONS so they stay ON.
"""
import os
import time
import urllib.parse

import requests

from .. import store

AUTH_URL = "https://www.tiktok.com/v2/auth/authorize/"
TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"
INIT_URL = "https://open.tiktokapis.com/v2/post/publish/inbox/video/init/"
STATUS_URL = "https://open.tiktokapis.com/v2/post/publish/status/fetch/"
VIDEO_LIST_URL = "https://open.tiktokapis.com/v2/video/list/"
USER_INFO_URL = "https://open.tiktokapis.com/v2/user/info/"
SCOPES = "user.info.basic,user.info.stats,video.list,video.upload"
VIDEO_FIELDS = "id,title,video_description,create_time,share_url,view_count,like_count,comment_count,share_count"
MB = 1024 * 1024
# Direct Post post_info: keep every interaction ON (never disable stitch/duet/comments)
POST_INFO_INTERACTIONS = {"disable_duet": False, "disable_stitch": False, "disable_comment": False}


def _redirect():
    return store.app_cred("TIKTOK_REDIRECT_URI")


def auth_url(channel):
    return AUTH_URL + "?" + urllib.parse.urlencode({
        "client_key": store.app_cred("TIKTOK_CLIENT_KEY"), "scope": SCOPES,
        "response_type": "code", "redirect_uri": _redirect(), "state": f"tiktok:{channel}"})


def _token_request(data):
    r = requests.post(TOKEN_URL, data={
        "client_key": store.app_cred("TIKTOK_CLIENT_KEY"),
        "client_secret": store.app_cred("TIKTOK_CLIENT_SECRET"), **data},
        headers={"Content-Type": "application/x-www-form-urlencoded"}).json()
    if "access_token" not in r:
        raise RuntimeError(f"TikTok token request failed: {r}")
    return r


def _keep(t, prev=None):
    """What we store for a channel: refresh token plus the cached access token and its expiry."""
    now = int(time.time())
    out = {**(prev or {}), **{k: t.get(k) for k in ("refresh_token", "open_id", "scope", "refresh_expires_in") if t.get(k)}}
    out["access_token"] = t["access_token"]
    out["access_expires_at"] = now + int(t.get("expires_in") or 3600)
    return out


def exchange_code(code):
    return _token_request({"code": code, "grant_type": "authorization_code", "redirect_uri": _redirect()})


def auth_finish(channel, redirected_url):
    q = urllib.parse.parse_qs(urllib.parse.urlparse(redirected_url).query)
    code = q.get("code", [redirected_url])[0]
    t = exchange_code(code)
    store.save_account(f"tiktok:{channel}", _keep(t))
    return t.get("open_id")


def _access_token(channel, min_left=600):
    """A valid access token; refreshes (and stores the rotated refresh token) only when
    the cached one has less than min_left seconds left."""
    a = store.account(f"tiktok:{channel}")
    if not a:
        raise SystemExit(f"No TikTok token for '{channel}'. Run: autopilot auth tiktok {channel}")
    if a.get("access_token") and int(a.get("access_expires_at") or 0) - time.time() > min_left:
        return a["access_token"]
    t = _token_request({"grant_type": "refresh_token", "refresh_token": a["refresh_token"]})
    # rotation: persist the new refresh token immediately
    store.save_account(f"tiktok:{channel}", _keep(t, a))
    return t["access_token"]


def _check(r, what):
    err = r.get("error") or {}
    if err.get("code") not in (None, "ok"):
        raise RuntimeError(f"TikTok {what} failed: {err}")
    return r.get("data") or {}


def list_videos(channel, pages=3):
    """The account's public videos, newest first, with view/like/comment/share counts."""
    token = _access_token(channel, min_left=6 * 3600)
    out, cursor = [], None
    for _ in range(pages):
        body = {"max_count": 20, **({"cursor": cursor} if cursor else {})}
        d = _check(requests.post(VIDEO_LIST_URL, params={"fields": VIDEO_FIELDS}, json=body, timeout=60,
                                 headers={"Authorization": f"Bearer {token}",
                                          "Content-Type": "application/json"}).json(), "video list")
        out += d.get("videos") or []
        if not d.get("has_more") or not d.get("cursor"):
            break
        cursor = d["cursor"]
    return out


def user_info(channel):
    token = _access_token(channel, min_left=6 * 3600)
    d = _check(requests.get(USER_INFO_URL, params={"fields": "open_id,display_name,avatar_url,follower_count"},
                            headers={"Authorization": f"Bearer {token}"}, timeout=60).json(), "user info")
    return d.get("user") or {}


def chunk_plan(size):
    if size <= 64 * MB:  # under 5 MB must be whole; up to 64 MB may be whole
        return size, 1
    chunk = 32 * MB
    return chunk, size // chunk


def post(channel, video_path, dry_run=False):
    size = os.path.getsize(video_path)
    chunk, count = chunk_plan(size)
    if dry_run:
        return {"status": "dry-run", "mode": "inbox", "size": size, "chunks": count}
    token = _access_token(channel)
    init = requests.post(INIT_URL, headers={"Authorization": f"Bearer {token}",
                                            "Content-Type": "application/json; charset=UTF-8"},
                         json={"source_info": {"source": "FILE_UPLOAD", "video_size": size,
                                               "chunk_size": chunk, "total_chunk_count": count}}).json()
    if init.get("error", {}).get("code") != "ok":
        raise RuntimeError(f"TikTok init failed: {init.get('error')}")
    url, pid = init["data"]["upload_url"], init["data"]["publish_id"]
    with open(video_path, "rb") as f:
        for i in range(count):
            start = i * chunk
            end = size - 1 if i == count - 1 else start + chunk - 1
            f.seek(start)
            part = f.read(end - start + 1)
            r = requests.put(url, data=part, timeout=600, headers={
                "Content-Type": "video/mp4", "Content-Length": str(len(part)),
                "Content-Range": f"bytes {start}-{end}/{size}"})
            if r.status_code not in (200, 201, 206):
                raise RuntimeError(f"TikTok chunk {i + 1}/{count} failed {r.status_code}: {r.text[:300]}")
    return {"status": "in-inbox-needs-tap", "publish_id": pid,
            "note": "Open TikTok, tap the inbox notification, paste caption, turn ON the AI label (mandatory, never skip), "
                    "check Stitch + Duet + Comments are ON, post."}


def check_status(channel, publish_id):
    token = _access_token(channel)
    return requests.post(STATUS_URL, headers={"Authorization": f"Bearer {token}",
                                              "Content-Type": "application/json; charset=UTF-8"},
                         json={"publish_id": publish_id}).json()
