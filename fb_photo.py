"""Schedule Facebook photo posts from photo_posts.json (status 'planned').

    python3 fb_photo.py            # schedule every planned post whose time is still >12 min ahead
    python3 fb_photo.py --dry-run
Each entry: id, channel, image (project-root relative), message, at ("YYYY-MM-DD HH:MM" Belgrade).
Results are written back into the entry (status, post_id, url).
"""
import json, sys
from datetime import timedelta
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from autopilot import store
from autopilot.publishers import meta

F = Path(__file__).parent / "photo_posts.json"
dry = "--dry-run" in sys.argv
data = json.loads(F.read_text(encoding="utf-8"))
for p in data["posts"]:
    if p.get("status") != "planned":
        continue
    at = store.parse_slot(p["at"])
    if at <= store.now_local() + timedelta(minutes=12):
        print(p["id"], "skipped: time passed"); continue
    r = meta.post_facebook_photo(p["channel"], store.ROOT / p["image"], p["message"], at, dry)
    print(p["id"], json.dumps(r, ensure_ascii=False))
    if not dry:
        p.update(r)
        F.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
