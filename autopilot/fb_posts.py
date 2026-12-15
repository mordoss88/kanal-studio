"""Facebook engagement posts (question posts) from data/fb_posts/posts.json, posted LIVE by post.yml.

  python3 -m autopilot.fb_posts            # dry run: what is due now
  python3 -m autopilot.fb_posts --live     # post every approved entry whose time has come (last 3 h)
  python3 -m autopilot.fb_posts --list     # everything, with status

Entry: id, channel (istorija | poljoprivreda), at ("YYYY-MM-DD HH:MM" Belgrade), message,
image (optional, path inside data/fb_posts/), image_kind (real-photo | own-render; AI images are refused),
image_credit (printed at the end of the message when set), status: draft -> approved (Milos OK) -> published.
Only "approved" entries are ever posted. Results (id, url) are written back into the entry.
"""
import argparse
import json
import sys
from datetime import timedelta
from pathlib import Path

from . import store
from .publishers import meta

DIR = Path(__file__).resolve().parent.parent / "data" / "fb_posts"
FILE = DIR / "posts.json"
WINDOW = timedelta(hours=3)


def load():
    return json.loads(FILE.read_text(encoding="utf-8")) if FILE.exists() else {"posts": []}


def save(data):
    FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def text_of(p):
    msg = p["message"].rstrip()
    if p.get("image_credit"):
        msg += f"\n\nFoto: {p['image_credit']}"
    return msg


def due(data, now=None):
    now = now or store.now_local()
    out = []
    for p in data["posts"]:
        if p.get("status") != "approved":
            continue
        at = store.parse_slot(p["at"])
        if at and at <= now + timedelta(minutes=5) and at > now - WINDOW:
            out.append(p)
    return out


def run(live=False):
    data = load()
    done = []
    for p in due(data):
        img = DIR / p["image"] if p.get("image") else None
        try:
            r = meta.post_facebook_feed(p["channel"], text_of(p), img, p.get("image_kind"), dry_run=not live)
        except SystemExit as e:
            r = {"status": "not-set-up", "error": str(e)}
        except Exception as e:  # noqa: BLE001
            r = {"status": "error", "error": f"{type(e).__name__}: {e}"}
        r["at"] = store.now_local().strftime("%Y-%m-%d %H:%M")
        done.append({"post": p["id"], **r})
        if live:
            fresh = load()   # re-read: another run may have written meanwhile
            for x in fresh["posts"]:
                if x["id"] == p["id"]:
                    x["result"] = r
                    if r["status"] == "published":
                        x["status"] = "published"
            save(fresh)
    return done


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args(argv)
    if a.list:
        for p in load()["posts"]:
            print(f"{p['at']}  {p['channel']:<14} {p.get('status'):<10} {p['id']}")
        return
    done = run(live=a.live)
    print(json.dumps(done, ensure_ascii=False, indent=2))
    bad = [d["post"] for d in done if d["status"] in ("error", "not-set-up")]
    if bad:
        sys.exit(f"FB post problems: {', '.join(bad)}")


if __name__ == "__main__":
    main()
