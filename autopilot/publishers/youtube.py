"""YouTube Shorts through the YouTube Data API v3 (videos.insert, resumable).

A vertical video of 3 minutes or less is shown as a Short. Until the Google
Cloud project passes the YouTube API audit, every API upload is locked to
private (projects created after 2020-07-28), so we upload private and Milos
flips it to public in Studio, or we set publishAt once audited.
Since 2026-12-15 post() flips it public right after upload with videos.update
(allowed with the full youtube scope), so no Studio tap is needed.
status.containsSyntheticMedia = true is YouTube's altered/synthetic disclosure.
"""
import json
import os
import time
import urllib.parse

import requests

from .. import store

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
# youtube = manage playlists (added 2026-12-02); upload + readonly kept for clarity
SCOPES = ("https://www.googleapis.com/auth/youtube https://www.googleapis.com/auth/youtube.upload "
          "https://www.googleapis.com/auth/youtube.readonly")
REDIRECT = "http://localhost"



RETRY_STATUS = {500, 502, 503, 504}
RETRY_WAITS = (5, 15, 45, 90)   # seconds; 5 tries in all


def _with_retries(what, call):
    """Run call(); retry on 5xx (YouTube now sends 503/504 + retryAvailable) or network errors."""
    for attempt, wait in enumerate((*RETRY_WAITS, None)):
        try:
            r = call()
        except (requests.ConnectionError, requests.Timeout) as e:
            if wait is None:
                raise
            print(f"YouTube {what}: {type(e).__name__}, retry {attempt + 1} in {wait}s")
        else:
            if r.status_code not in RETRY_STATUS or wait is None:
                return r
            print(f"YouTube {what}: HTTP {r.status_code}, retry {attempt + 1} in {wait}s")
        time.sleep(wait)


def _upload_resumable(session_url, video_path, size, token):
    """PUT the file; after a 5xx or dropped connection ask YouTube how much it has and resume."""
    auth = {"Authorization": f"Bearer {token}"}
    offset = 0
    for attempt, wait in enumerate((*RETRY_WAITS, None)):
        try:
            with open(video_path, "rb") as f:
                f.seek(offset)
                hdr = {**auth, "Content-Type": "video/mp4"}
                if offset:
                    hdr["Content-Range"] = f"bytes {offset}-{size - 1}/{size}"
                r = requests.put(session_url, data=f, timeout=1200, headers=hdr)
            if r.status_code not in RETRY_STATUS:
                return r
            print(f"YouTube upload: HTTP {r.status_code}, retry {attempt + 1}")
        except (requests.ConnectionError, requests.Timeout) as e:
            print(f"YouTube upload: {type(e).__name__}, retry {attempt + 1}")
            r = None
        if wait is None:
            if r is None:
                raise RuntimeError("YouTube upload failed: connection kept dropping")
            return r
        time.sleep(wait)
        st = _with_retries("status", lambda: requests.put(
            session_url, timeout=60, headers={**auth, "Content-Range": f"bytes */{size}"}))
        if st.status_code in (200, 201):
            return st                       # it had arrived after all
        if st.status_code == 308:
            rng = st.headers.get("Range")   # e.g. "bytes=0-1048575"
            offset = int(rng.split("-")[1]) + 1 if rng else 0
        elif st.status_code == 404:
            raise RuntimeError("YouTube upload session expired; post again")

def auth_url():
    return AUTH_URL + "?" + urllib.parse.urlencode({
        "client_id": store.app_cred("GOOGLE_CLIENT_ID"), "redirect_uri": REDIRECT,
        "response_type": "code", "scope": SCOPES, "access_type": "offline",
        "prompt": "consent select_account"})


def auth_finish(channel, redirected_url):
    """Milos signs in as the channel's Google account; the browser lands on
    http://localhost/?code=... (page fails to load, that's fine) -> pass that URL."""
    q = urllib.parse.parse_qs(urllib.parse.urlparse(redirected_url).query)
    code = q.get("code", [redirected_url])[0]
    r = requests.post(TOKEN_URL, data={
        "code": code, "client_id": store.app_cred("GOOGLE_CLIENT_ID"),
        "client_secret": store.app_cred("GOOGLE_CLIENT_SECRET"),
        "redirect_uri": REDIRECT, "grant_type": "authorization_code"})
    tok = r.json()
    if "refresh_token" not in tok:
        raise RuntimeError(f"Google token exchange failed: {tok}")
    me = requests.get("https://www.googleapis.com/youtube/v3/channels",
                      params={"part": "snippet", "mine": "true"},
                      headers={"Authorization": f"Bearer {tok['access_token']}"}).json()
    title = (me.get("items") or [{}])[0].get("snippet", {}).get("title")
    store.save_account(f"youtube:{channel}", {"refresh_token": tok["refresh_token"], "channel_title": title})
    return title


def _access_token(channel):
    a = store.account(f"youtube:{channel}")
    if not a:
        raise SystemExit(f"No YouTube token for '{channel}'. Run: autopilot auth youtube {channel}")
    r = requests.post(TOKEN_URL, data={
        "client_id": store.app_cred("GOOGLE_CLIENT_ID"),
        "client_secret": store.app_cred("GOOGLE_CLIENT_SECRET"),
        "refresh_token": a["refresh_token"], "grant_type": "refresh_token"}).json()
    if "access_token" not in r:
        raise RuntimeError(f"Google token refresh failed: {r}")
    return r["access_token"], a.get("channel_title")


def title_from_caption(caption, fallback):
    first = (caption or "").strip().split("\n")[0].strip() or fallback
    return first[:100]


def find_recent(token, title, hours=36):
    """Duplicate guard (2026-12-10): a run that was cancelled after uploading lost its results and the next run
    uploaded the same Short again. Look at the channel's latest uploads for the same title. Never raises."""
    import time
    from datetime import datetime, timezone
    try:
        h = {"Authorization": f"Bearer {token}"}
        ch = requests.get("https://www.googleapis.com/youtube/v3/channels", params={
            "part": "contentDetails", "mine": "true"}, headers=h, timeout=60).json()
        up = ch["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
        rows = requests.get("https://www.googleapis.com/youtube/v3/playlistItems", params={
            "part": "snippet,contentDetails", "playlistId": up, "maxResults": 15}, headers=h, timeout=60).json()["items"]
        cutoff = time.time() - hours * 3600
        for r in rows:
            sn = r["snippet"]
            t = datetime.strptime(r["contentDetails"].get("videoPublishedAt", sn["publishedAt"])[:19],
                                  "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
            if t >= cutoff and " ".join(sn["title"].split()).lower() == " ".join(title.split()).lower():
                vid = sn["resourceId"]["videoId"]
                return {"id": vid, "url": f"https://youtube.com/shorts/{vid}"}
    except Exception as e:  # noqa: BLE001
        print(f"[youtube] duplicate check skipped: {e}")
    return None


def unschedule_old_copies(token, title, keep=None):
    """2026-12-27 (Zaljubila se u Kineza): an old upload of the same video (old music, Dec 2) was dropped
    from the list and "stays private", but it still had a YouTube publishAt for the slot. The runner
    uploaded the new file at 19:49 and YouTube itself published the old copy at 20:00: the Short went
    out twice. find_recent misses it (only 36 h back). Before a new upload, take the publishAt off every
    private copy with the same title among the channel's latest 50 uploads, so it simply stays private.
    Returns the ids it changed. Never raises."""
    changed = []
    try:
        h = {"Authorization": f"Bearer {token}"}
        ch = requests.get("https://www.googleapis.com/youtube/v3/channels", params={
            "part": "contentDetails", "mine": "true"}, headers=h, timeout=60).json()
        up = ch["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
        rows = requests.get("https://www.googleapis.com/youtube/v3/playlistItems", params={
            "part": "snippet", "playlistId": up, "maxResults": 50}, headers=h, timeout=60).json()["items"]
        want = " ".join(title.split()).lower()
        ids = [r["snippet"]["resourceId"]["videoId"] for r in rows
               if " ".join(r["snippet"]["title"].split()).lower() == want]
        ids = [i for i in ids if i != keep]
        if not ids:
            return changed
        vids = requests.get("https://www.googleapis.com/youtube/v3/videos", params={
            "part": "status", "id": ",".join(ids)}, headers=h, timeout=60).json().get("items", [])
        for v in vids:
            st = v.get("status", {})
            if st.get("privacyStatus") != "private" or not st.get("publishAt"):
                continue
            r = requests.put("https://www.googleapis.com/youtube/v3/videos", params={"part": "status"},
                             headers={**h, "Content-Type": "application/json"}, timeout=60,
                             data=json.dumps({"id": v["id"], "status": {
                                 "privacyStatus": "private", "selfDeclaredMadeForKids": False,
                                 "embeddable": st.get("embeddable", True), "license": st.get("license", "youtube"),
                                 "publicStatsViewable": st.get("publicStatsViewable", True),
                                 "containsSyntheticMedia": True}}))
            if r.status_code < 400 and not r.json().get("status", {}).get("publishAt"):
                changed.append(v["id"])
                print(f"[youtube] old copy {v['id']} had publishAt {st['publishAt']}: schedule removed, stays private")
            else:
                print(f"[youtube] could not unschedule old copy {v['id']}: {r.status_code} {r.text[:200]}")
    except Exception as e:  # noqa: BLE001
        print(f"[youtube] old-copy schedule check skipped: {e}")
    return changed


def make_public(token, vid):
    """Flip an uploaded video to public (2026-12-15). Our unaudited Google project gets every
    videos.insert locked to private, but videos.update with the full youtube scope can make it
    public, so the Short goes live without Milos tapping in Studio. Returns True on success, never raises."""
    try:
        h = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        r = requests.put("https://www.googleapis.com/youtube/v3/videos", params={"part": "status"},
                         headers=h, timeout=60, data=json.dumps({"id": vid, "status": {
                             "privacyStatus": "public", "selfDeclaredMadeForKids": False,
                             "embeddable": True, "license": "youtube", "publicStatsViewable": True,
                             "containsSyntheticMedia": True}}))
        return r.status_code < 400 and r.json().get("status", {}).get("privacyStatus") == "public"
    except Exception:
        return False


def post(channel, ch_conf, video_path, caption, title,
         publish_at=None, dry_run=False):
    yt = ch_conf.get("youtube", {})
    audited = yt.get("audited", False)
    privacy = "public" if audited and not publish_at else "private"
    status = {"privacyStatus": privacy, "selfDeclaredMadeForKids": False,
              "containsSyntheticMedia": True}
    if publish_at and audited:
        status["publishAt"] = publish_at.astimezone(store.TZ).isoformat()
    body = {"snippet": {"title": title, "description": caption,
                        "categoryId": str(yt.get("category_id", 27)),
                        "defaultLanguage": ch_conf.get("language", "sr"),
                        "tags": yt.get("tags", [])},
            "status": status}
    if dry_run:
        who = (store.account(f"youtube:{channel}") or {}).get("channel_title")
        return {"status": "dry-run", "account": who, "request": body}
    token, who = _access_token(channel)
    dup = find_recent(token, title)
    if dup:
        live = privacy == "public" or (not publish_at and make_public(token, dup["id"]))
        return {"status": "published" if live else "private-needs-tap", **dup, "account": who,
                "note": "found already uploaded (duplicate guard)"}
    unscheduled = unschedule_old_copies(token, title)
    size = os.path.getsize(video_path)
    headers = {"Authorization": f"Bearer {token}",
               "Content-Type": "application/json; charset=UTF-8",
               "X-Upload-Content-Type": "video/mp4",
               "X-Upload-Content-Length": str(size)}
    init = _with_retries("init", lambda: requests.post(
        UPLOAD_URL, params={"uploadType": "resumable", "part": "snippet,status"},
        headers=headers, data=json.dumps(body), timeout=120))
    if init.status_code >= 400:
        raise RuntimeError(f"YouTube init failed {init.status_code}: {init.text[:500]}")
    up = _upload_resumable(init.headers["Location"], video_path, size, token)
    vid = up.json()["id"]
    state = "scheduled" if status.get("publishAt") else ("published" if privacy == "public"
                                                         else "private-needs-tap")
    if state == "private-needs-tap" and not publish_at and make_public(token, vid):
        state = "published"
    out = {"status": state, "id": vid, "url": f"https://youtube.com/shorts/{vid}",
           "account": who}
    from .. import playlists   # put the new video in its playlist(s); never fails the post
    added = playlists.add_new(channel, vid)
    if added:
        out["playlists"] = added
    if unscheduled:
        out["unscheduled_old_copies"] = unscheduled
    return out
