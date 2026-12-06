"""Step 1 of docs/ARCHITECTURE.md: copy tracker.json videos into data/videos/<id>.json.

  python3 -m autopilot.migrate --tracker /mnt/project-files/tracker/tracker.json [--ids a,b] [--force] [--dry-run]

One file per video, same fields as the tracker entry. A caption kept in a
caption_file is copied inline (Actions has no project files). Other top-level
tracker keys (profiles, dramas, ...) go to data/tracker_extra.json.
Existing data/videos files are kept unless --force. tracker.json is never changed.
"""
import argparse
import json
from pathlib import Path

from . import store


def migrate(tracker_path, root=None, ids=None, force=False, dry_run=False):
    tracker_path = Path(tracker_path)
    root = Path(root) if root else tracker_path.parent.parent
    data = store.load_json(tracker_path)
    if not data:
        raise SystemExit(f"No tracker at {tracker_path}")
    out = {"written": [], "kept": [], "skipped": []}
    for v in data.get("videos", []):
        vid = v.get("id", "")
        if ids and vid not in ids:
            continue
        if not store.VIDEO_ID.match(vid):
            out["skipped"].append({"id": vid, "reason": "bad id"})
            continue
        path = store.video_file(vid)
        if path.exists() and not force:
            out["kept"].append(vid)
            continue
        v = dict(v)
        if not v.get("caption") and v.get("caption_file"):
            try:
                v["caption"] = (root / v["caption_file"]).read_text(encoding="utf-8").strip()
            except OSError:
                pass
        if not dry_run:
            store.save_json(path, v)
        out["written"].append(vid)
    extra = {k: val for k, val in data.items() if k not in ("videos", "updated")}
    if extra and not ids and not dry_run:
        store.save_json(store.TRACKER_EXTRA, extra)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tracker", default=str(store.TRACKER))
    ap.add_argument("--root", help="project files root for caption_file paths (default: tracker's parent's parent)")
    ap.add_argument("--ids", help="comma list of video ids (default: all)")
    ap.add_argument("--force", action="store_true", help="overwrite existing data/videos files")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    res = migrate(a.tracker, a.root, set(a.ids.split(",")) if a.ids else None, a.force, a.dry_run)
    print(json.dumps({k: (len(v) if k == "kept" else v) for k, v in res.items()}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
