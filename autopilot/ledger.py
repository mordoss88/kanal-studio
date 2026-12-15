"""Posted-video ledger (2026-12-08, Milos: never post the same video twice on the same network).

One fingerprint per video file (sha256 of the bytes). Before any post or schedule, cli.post asks
check(): if the same file is already posted/scheduled on that channel + platform under ANOTHER
tracker id, the post is skipped as a duplicate. Different videos that share photos are fine.
The ledger is seeded from tracker publish results the first time, so videos posted before the
ledger existed count too. Fingerprints come from the local file, or from the sha256 that
handoff/ingest stored for Release media (no download needed).
"""
import hashlib
import json
import os
from pathlib import Path

from . import store

LIVE = {"published", "scheduled", "private-needs-tap", "in-inbox-needs-tap", "manual"}
_HASHES = {}


def _path():
    if os.environ.get("AUTOPILOT_LEDGER"):
        return Path(os.environ["AUTOPILOT_LEDGER"])
    data = getattr(store, "DATA", None)   # repo: data/state is committed by post.yml; running copy: tracker/
    return (Path(data) / "state" if data else store.ROOT / "tracker") / "posted_ledger.json"


def fingerprint(path):
    p = Path(path)
    st = p.stat()
    key = (str(p), st.st_size, int(st.st_mtime))
    if key not in _HASHES:
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        _HASHES[key] = h.hexdigest()
    return _HASHES[key]


def video_sha(v, platform):
    """sha256 of the file this video sends to platform (TikTok uses file_tiktok when set)."""
    key = "file_tiktok" if platform == "tiktok" and v.get("file_tiktok") else "file"
    if v.get(key):
        p = store.ROOT / v[key]
        if p.is_file():
            return fingerprint(p)
    role = "tiktok" if key == "file_tiktok" else "video"
    for f in ((v.get("media") or {}).get("files") or {}).values():
        if f.get("role", "video") == role and f.get("sha256"):
            return f["sha256"]
    return None


def _load():
    p = _path()
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return seed()


def _save(data):
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def seed():
    """Build the ledger from tracker publish results."""
    data = {"entries": []}
    for v in store.tracker().get("videos", []):
        try:
            name, _ = store.channel_for_profile(v.get("profile", ""))
        except (SystemExit, Exception):
            continue
        for platform, r in (v.get("publish") or {}).items():
            if not isinstance(r, dict) or r.get("status") not in LIVE:
                continue
            sha = video_sha(v, platform)
            if sha:
                data["entries"].append({"key": f"{name}:{platform}", "sha256": sha, "video": v["id"],
                                        "url": r.get("url"), "status": r.get("status")})
    _save(data)
    return data


def check(channel, platform, v):
    """Earlier entry if this exact file is already live on channel+platform under another id, else None."""
    sha = video_sha(v, platform)
    if not sha:
        return None
    key = f"{channel}:{platform}"
    for e in _load()["entries"]:
        if e["key"] == key and e["sha256"] == sha and e["video"] != v["id"]:
            return e
    return None


def record(channel, platform, v, result):
    if result.get("status") not in LIVE:
        return
    sha = video_sha(v, platform)
    if not sha:
        return
    data, key = _load(), f"{channel}:{platform}"
    if not any(e["key"] == key and e["sha256"] == sha and e["video"] == v["id"] for e in data["entries"]):
        data["entries"].append({"key": key, "sha256": sha, "video": v["id"],
                                "url": result.get("url"), "status": result.get("status")})
        _save(data)


def forget(channel, platform, video_id):
    """Drop a video's entry for channel+platform (its post was deleted, e.g. before a repost)."""
    data, key = _load(), f"{channel}:{platform}"
    keep = [e for e in data["entries"] if not (e["key"] == key and e["video"] == video_id)]
    if len(keep) != len(data["entries"]):
        data["entries"] = keep
        _save(data)
