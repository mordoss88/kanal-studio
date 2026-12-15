"""Project paths, tracker access, channel config and token storage."""
import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(os.environ.get("AUTOPILOT_PROJECT_ROOT", "/mnt/project-files"))
TOOL_DIR = Path(__file__).resolve().parent.parent
TRACKER = ROOT / "tracker" / "tracker.json"
CHANNELS = TOOL_DIR / "channels.json"
DATA = Path(os.environ.get("AUTOPILOT_DATA", TOOL_DIR / "data"))
VIDEOS_DIR = DATA / "videos"
TRACKER_EXTRA = DATA / "tracker_extra.json"  # profiles/dramas copied from tracker.json
SECRETS = Path(os.environ.get("AUTOPILOT_SECRETS", TOOL_DIR / "secrets" / "tokens.json"))
RUNLOG = Path(os.environ.get("AUTOPILOT_RUNLOG", TOOL_DIR / "runs.log"))
TZ = ZoneInfo("Europe/Belgrade")


def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)


# ---------- channels ----------

def channels():
    return load_json(CHANNELS, {})["channels"]


def channel_for_profile(profile):
    for name, ch in channels().items():
        if profile in ch.get("tracker_profiles", [name]):
            return name, ch
    raise SystemExit(f"No channel in channels.json covers tracker profile '{profile}'")


# ---------- tracker ----------
# Transition (docs/ARCHITECTURE.md step 1): videos live one file per video in
# data/videos/<id>.json in the repo. The legacy tracker.json (Video generation
# project) is still read; a video present in both is taken from data/videos.
# Writes go back to where the video lives, so the running copy (no data/videos)
# behaves exactly as before.

VIDEO_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$")


def video_file(video_id):
    if not VIDEO_ID.match(video_id or ""):
        raise SystemExit(f"Bad video id {video_id!r} (letters, digits, . _ - only)")
    return VIDEOS_DIR / f"{video_id}.json"


def repo_videos():
    out = {}
    if VIDEOS_DIR.is_dir():
        for f in sorted(VIDEOS_DIR.glob("*.json")):
            v = load_json(f)
            if isinstance(v, dict) and v.get("id") == f.stem:
                out[f.stem] = v
    return out


def has_tracker():
    return TRACKER.exists() or any(VIDEOS_DIR.glob("*.json"))


def tracker():
    legacy = load_json(TRACKER)
    data = dict(legacy) if legacy else dict(load_json(TRACKER_EXTRA, {}))
    repo = repo_videos()
    videos = [repo.pop(v["id"], v) for v in (legacy or {}).get("videos", [])]
    videos += list(repo.values())
    data["videos"] = videos
    return data


def save_video(v):
    path = video_file(v["id"])
    if load_json(path) != v:
        save_json(path, v)


def save_tracker(data):
    """Write each video back where it lives: data/videos if it has a file there,
    else tracker.json (new videos go to tracker.json while it exists)."""
    in_repo = set(repo_videos())
    legacy = load_json(TRACKER)
    by_id = {v["id"]: v for v in data["videos"]}
    for vid in in_repo & set(by_id):
        save_video(by_id[vid])
    if legacy is None:
        for vid, v in by_id.items():
            if vid not in in_repo:
                save_video(v)
        return
    out = {k: val for k, val in data.items() if k != "videos"}
    kept, seen = [], set()
    for v in legacy.get("videos", []):
        seen.add(v["id"])  # repo copy wins; legacy keeps its own entry untouched
        kept.append(v if v["id"] in in_repo else by_id.get(v["id"], v))
    kept += [v for vid, v in by_id.items() if vid not in seen and vid not in in_repo]
    out["videos"] = kept
    out["updated"] = now_local().strftime("%Y-%m-%d %H:%M")
    save_json(TRACKER, out)


def find_video(video_id):
    for v in tracker()["videos"]:
        if v["id"] == video_id:
            return v
    raise SystemExit(f"Video '{video_id}' not found in {VIDEOS_DIR} or {TRACKER}")


def record_publish(video_id, platform, result):
    """Re-read right before writing (other threads edit it too)."""
    data = tracker()
    for v in data["videos"]:
        if v["id"] == video_id:
            v.setdefault("publish", {})[platform] = result
            break
    else:
        raise SystemExit(f"Video '{video_id}' vanished from tracker")
    save_tracker(data)


# ---------- media ----------
MEDIA_CACHE = Path(os.environ.get("AUTOPILOT_MEDIA_CACHE", "/tmp/autopilot-media"))


def has_media(v):
    """True if the video's file is in project files or ingested into a Release."""
    return bool((v.get("file") and (ROOT / v["file"]).is_file())
                or (v.get("media") or {}).get("status") == "ready")


def media_path(v, key="file"):
    """Local path of a video's file: the project-files copy when it exists (running copy),
    else the Release asset from handoff/ingest, downloaded once with GH_TOKEN. None if neither."""
    if v.get(key):
        local = ROOT / v[key]
        if local.is_file():
            return local
    media = v.get("media") or {}
    if media.get("status") != "ready":
        return None
    role = "tiktok" if key == "file_tiktok" else "video"
    f = next((f for f in (media.get("files") or {}).values() if f.get("role", "video") == role), None)
    if not f:
        return None
    dest = MEDIA_CACHE / v["id"] / f["name"]
    if dest.is_file() and dest.stat().st_size == f.get("size"):
        return dest
    import requests
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not token:
        raise SystemExit(f"Need GH_TOKEN to download {f['name']} from release {media.get('release')}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with requests.get(f["api_url"], headers={"Authorization": f"Bearer {token}",
                                             "Accept": "application/octet-stream"}, stream=True, timeout=300) as r:
        r.raise_for_status()
        with open(dest, "wb") as out:
            out.writelines(r.iter_content(1 << 20))
    return dest


def parse_slot(text):
    """'2026-12-01 19:00 CET' -> aware datetime in Belgrade time."""
    if not text:
        return None
    parts = text.replace("CET", "").replace("CEST", "").strip()
    try:
        return datetime.strptime(parts, "%Y-%m-%d %H:%M").replace(tzinfo=TZ)
    except ValueError:
        return None


def now_local():
    return datetime.now(TZ)


# ---------- secrets ----------
# App credentials come from env vars first, then secrets/tokens.json "apps".
# Per-channel user tokens live in secrets/tokens.json "accounts" (they rotate,
# so they need a writable store). Never commit secrets/.

def secrets():
    return load_json(SECRETS, {"apps": {}, "accounts": {}})


def app_cred(name):
    val = os.environ.get(name) or secrets().get("apps", {}).get(name)
    if not val:
        raise SystemExit(f"Missing {name}: set it as an env var or in {SECRETS} apps")
    return val


def account(key):
    return secrets().get("accounts", {}).get(key)


def meta_account(channel, platform=None):
    """Meta login for a channel. Facebook uses channels.json meta.fb_account when that login exists
    (2026-12-14: poljoprivreda FB = new page 'Zanimljiva poljoprivreda TV', token meta:poljo-fb;
    its Instagram is still linked to the old page, so IG keeps meta:poljoprivreda)."""
    if platform == "facebook":
        alt = channels().get(channel, {}).get("meta", {}).get("fb_account")
        if alt:
            # 2026-12-16 (Milos: stop posting on the old Poljo page): no fallback to meta:{channel}.
            # A missing fb_account token must fail loudly, never post to the old page instead.
            return account(f"meta:{alt}")
    return account(f"meta:{channel}")


def save_account(key, data):
    s = secrets()
    s.setdefault("accounts", {})[key] = {**data, "saved_at": int(time.time())}
    save_json(SECRETS, s)
    os.chmod(SECRETS, 0o600)
