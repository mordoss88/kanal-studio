"""Mark long-past "scheduled" videos as posted when there is proof they went out (2026-12-15 audit:
31 entries from Nov 29 - Dec 9 still said "scheduled", so runway, the Planned tab and the tracker page
were wrong for them).

  python3 -m autopilot.reconcile            # list what would change
  python3 -m autopilot.reconcile --apply    # write data/videos/*.json and tracker.json (where present)

A video is marked posted only if its slot passed 3+ days ago AND it has a publish result in a
finished state or pulled stats. Videos with no proof are listed under "no_proof" and left alone.
"""
import argparse
import json
from datetime import timedelta

from . import store

DONE = {"published", "scheduled", "private-needs-tap", "in-inbox-needs-tap", "manual"}


def fix(videos, now=None, days=3):
    """Mutates the stale entries in videos; returns (changed ids, ids without proof)."""
    now = now or store.now_local()
    changed, no_proof = [], []
    for v in videos:
        slot = store.parse_slot(v.get("scheduled"))
        if v.get("status") != "scheduled" or not slot or slot > now - timedelta(days=days):
            continue
        proof = any(isinstance(r, dict) and r.get("status") in DONE for r in (v.get("publish") or {}).values()) \
            or bool(v.get("stats"))
        if not proof:
            no_proof.append(v["id"])
            continue
        v["status"] = "posted"
        v.setdefault("posted", v["scheduled"])
        changed.append(v["id"])
    return changed, no_proof


def run(apply=False):
    out = {"repo": [], "tracker": [], "no_proof": []}
    for vid, v in sorted(store.repo_videos().items()):
        changed, no_proof = fix([v])
        out["repo"] += changed
        out["no_proof"] += no_proof
        if changed and apply:
            store.save_video(v)
    legacy = store.load_json(store.TRACKER)
    if legacy:
        changed, no_proof = fix(legacy.get("videos", []))
        out["tracker"] = changed
        out["no_proof"] = sorted(set(out["no_proof"]) | set(no_proof))
        if changed and apply:
            store.save_json(store.TRACKER, legacy)
    out["applied"] = apply
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true")
    print(json.dumps(run(ap.parse_args().apply), ensure_ascii=False, indent=2))
