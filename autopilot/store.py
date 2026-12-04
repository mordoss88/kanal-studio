"""Project paths, tracker access, channel config and token storage."""
import json
import os
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(os.environ.get("AUTOPILOT_PROJECT_ROOT", "/mnt/project-files"))
TOOL_DIR = Path(__file__).resolve().parent.parent
TRACKER = ROOT / "tracker" / "tracker.json"
CHANNELS = TOOL_DIR / "channels.json"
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

def tracker():
    return load_json(TRACKER)


def find_video(video_id):
    for v in tracker()["videos"]:
        if v["id"] == video_id:
            return v
    raise SystemExit(f"Video '{video_id}' not found in {TRACKER}")


def record_publish(video_id, platform, result):
    """Re-read the tracker right before writing (other threads edit it too)."""
    data = tracker()
    for v in data["videos"]:
        if v["id"] == video_id:
            v.setdefault("publish", {})[platform] = result
            break
    else:
        raise SystemExit(f"Video '{video_id}' vanished from tracker")
    data["updated"] = now_local().strftime("%Y-%m-%d %H:%M")
    save_json(TRACKER, data)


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


def save_account(key, data):
    s = secrets()
    s.setdefault("accounts", {})[key] = {**data, "saved_at": int(time.time())}
    save_json(SECRETS, s)
    os.chmod(SECRETS, 0o600)
