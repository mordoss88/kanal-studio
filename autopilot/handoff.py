"""Hand a finished video over to Kanal Studio (docs/ARCHITECTURE.md, "Handing over a video").

Run from a clone of the repo, in the Video generation project:

  python3 -m autopilot.handoff <video-id> --from entry.json [--runner actions]   # new video / changed fields
  python3 -m autopilot.handoff <video-id> [--dry-run] [--no-push]               # files changed, entry as stored
  python3 -m autopilot.handoff <video-id> --from entry.json      # a test: {"profile": "none", "title", "file"}, no caption
  python3 -m autopilot.handoff --verify     # queued copies still equal to the files in project files?

1. Pushes the mp4 (and the optional TikTok cut, "file_tiktok") to the
   orphan branch media-inbox as inbox/<id>/<id>.mp4 and inbox/<id>/<id>-tiktok.mp4.
2. Writes data/videos/<id>.json (the ONLY list of videos; caption inline,
   media.status = "pending") and pushes it to main. That push starts ingest.yml,
   which moves the files to the Release media-<id> and fills in media.files.

Files come from AUTOPILOT_PROJECT_ROOT (default /mnt/project-files). GitHub refuses
files over 100 MB in a push.
"""
import argparse
import hashlib
import json
import time

from . import store
from .gitops import INBOX, build_tree, commit_tree, fetch_inbox, git

MAX_BYTES = 100 * 1000 * 1000
WARN_BYTES = 50 * 1000 * 1000


NO_ACCOUNT = "none"   # profile of a test or a video with no account yet: only watched on the dashboard, never posted


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def media_files(v):
    """{inbox name: local path} for the video's files."""
    vid = v["id"]
    if not v.get("file"):
        raise SystemExit(f"Video '{vid}' has no file")
    out = {}
    for key, suffix in (("file", ""), ("file_tiktok", "-tiktok")):
        if not v.get(key):
            continue
        path = store.ROOT / v[key]
        if not path.is_file():
            raise SystemExit(f"File missing: {path}")
        size = path.stat().st_size
        if size >= MAX_BYTES:
            raise SystemExit(f"{path} is {size / 1e6:.0f} MB; GitHub refuses files of 100 MB or more")
        out[f"{vid}{suffix}{path.suffix.lower() or '.mp4'}"] = path
    return out


def video_json(v, files, old=None):
    out = dict(v)
    if not out.get("caption") and out.get("caption_file"):
        out["caption"] = (store.ROOT / out["caption_file"]).read_text(encoding="utf-8").strip()
    if not out.get("caption") and out.get("profile") != NO_ACCOUNT:
        raise SystemExit(f"Video '{v['id']}' has no caption")
    sums = {name: sha256(p) for name, p in files.items()}
    old_media = (old or {}).get("media") or {}
    old_sums = {n: f.get("sha256") for n, f in (old_media.get("files") or {}).items()}
    if old_media.get("status") == "ready" and old_sums == sums:
        out["media"] = old_media      # same files already ingested: nothing to move
        return out, False
    out["media"] = {"status": "pending", "release": f"media-{v['id']}",
                    "files": {n: {"sha256": s, "size": files[n].stat().st_size} for n, s in sums.items()},
                    "handed_over": store.now_local().strftime("%Y-%m-%d %H:%M")}
    return out, True


def push_inbox(repo, vid, files, remote="origin", tries=4):
    for i in range(tries):
        tip = fetch_inbox(repo, remote)
        add = {f"inbox/{vid}/{name}": path for name, path in files.items()}
        tree = build_tree(repo, tip, add=add)
        c = commit_tree(repo, tree, f"handoff {vid}", parent=tip)
        lease = f"--force-with-lease=refs/heads/{INBOX}:{tip or ''}"
        if git(repo, "-c", "push.negotiate=true", "push", lease, remote, f"{c}:refs/heads/{INBOX}", check=False) is not None:
            return c
        time.sleep(2 * (i + 1))
    raise SystemExit("Could not push to media-inbox (kept changing); try again")


def merge_entry(base, theirs, ours):
    """Three-way merge of one entry by field: a field we changed is ours, the rest is what main has now.
    "publish" and "stats" are merged per platform."""
    missing, out = object(), {}
    for k in [*theirs, *(k for k in ours if k not in theirs)]:
        b, t, o = (d.get(k, missing) for d in (base, theirs, ours))
        if k in ("publish", "stats") and isinstance(t, dict) and isinstance(o, dict):
            val = merge_entry(b if isinstance(b, dict) else {}, t, o)
        elif k == "media" and isinstance(t, dict) and isinstance(o, dict) and t.get("status") == "ready" and \
                {n: f.get("sha256") for n, f in (t.get("files") or {}).items()} == \
                {n: f.get("sha256") for n, f in (o.get("files") or {}).items()}:
            val = t   # ingest already moved these same files
        else:
            val = t if o == b else o
        if val is not missing:
            out[k] = val
    return out


def resolve_entries(repo):
    """Finish a stopped rebase when only data/videos/*.json conflict. False: somebody has to look (caller aborts).
    2026-12-28: a video handed over again while ingest wrote its first copy conflicts on every try."""
    for _ in range(20):   # one round per replayed commit
        paths = (git(repo, "diff", "--name-only", "--diff-filter=U", check=False) or "").splitlines()
        if not paths:
            return False
        for p in paths:
            sides = [git(repo, "show", f":{n}:{p}", check=False) for n in (1, 2, 3)]   # base, main, ours
            if not (p.startswith("data/videos/") and p.endswith(".json") and all(sides)):
                return False
            store.save_json(repo / p, merge_entry(*map(json.loads, sides)))
            git(repo, "add", "--", p)
        if git(repo, "diff", "--cached", "--quiet", check=False) is not None:
            step = "--skip"       # main already says the same
        else:
            step = "--continue"
        if git(repo, "-c", "user.name=kanal-studio", "-c", "user.email=kanal-studio@users.noreply.github.com",
               "rebase", step, env={"GIT_EDITOR": "true"}, check=False) is not None:
            return True
    return False


def push_main(repo, paths, message, remote="origin", branch="main", tries=8):
    """Commit paths (one path or a list) in one commit and push it to branch.
    2026-12-13: a batch handoff pushes main every ~5 s, so the push can lose the race again and again.
    Each try rebases onto the newest main; the waits grow (2, 4 ... 14 s, ~1 min in all).
    Conflicts inside video entries are merged by field; any other failed rebase is aborted, so the next try starts clean."""
    paths = [paths] if not isinstance(paths, (list, tuple)) else list(paths)
    rels = [str(p.relative_to(repo)) for p in paths]
    git(repo, "add", "--", *rels)
    if git(repo, "diff", "--cached", "--quiet", "--", *rels, check=False) is not None:
        return False   # nothing changed
    git(repo, "-c", "user.name=kanal-studio", "-c", "user.email=kanal-studio@users.noreply.github.com",
        "commit", "-m", message, "--", *rels)
    for i in range(tries):
        if git(repo, "pull", "--rebase", remote, branch, check=False) is None and not resolve_entries(repo):
            git(repo, "rebase", "--abort", check=False)
        elif git(repo, "-c", "push.negotiate=true", "push", remote, f"HEAD:{branch}", check=False) is not None:
            return True
        if i + 1 < tries:
            time.sleep(2 * (i + 1))
    raise SystemExit(f"Could not push {', '.join(rels)} to {branch} after {tries} tries")


KEEP = ("publish", "stats", "media", "runner", "posted")   # written by the robot; a --from file never wipes them


def source_entry(video_id, old, entry=None):
    """The video's entry. data/videos/<id>.json is the only list (the old tracker.json is retired).
    entry = fields for a new video or changes to an existing one (from --from file.json): they win
    over the stored copy, except the robot's own results (KEEP), which are merged, never replaced."""
    if entry is None:
        if old is None:
            raise SystemExit(f"Video '{video_id}' is not in data/videos yet: pass its entry with --from <file.json>")
        return old
    if entry.get("id", video_id) != video_id:
        raise SystemExit(f"--from file is for '{entry.get('id')}', not '{video_id}'")
    v = {**(old or {}), **entry, "id": video_id}
    for key in KEEP:
        if (old or {}).get(key) is None:
            continue
        if isinstance(old[key], dict) and key in ("publish", "stats"):
            v[key] = {**entry.get(key, {}), **old[key]}
        else:
            v[key] = old[key]
    for need in ("profile", "title"):
        if not v.get(need):
            raise SystemExit(f"Video '{video_id}' needs a '{need}'")
    if v["profile"] == NO_ACCOUNT:   # 2026-12-31: shows under "Watch videos", and nothing may queue it
        if v.get("autopilot") or v.get("runner"):
            raise SystemExit(f"Video '{video_id}' has no account (profile 'none'), so it can't be queued")
        v.setdefault("status", "ready")
        return v
    store.channel_for_profile(v["profile"])   # unknown profile = stop here, not at posting time
    return v


def handoff(video_id, dry_run=False, push=True, remote="origin", branch="main", runner=None, entry=None):
    repo = store.DATA.parent
    path = store.video_file(video_id)
    old = store.load_json(path)
    v = source_entry(video_id, old, entry)
    if runner and v["profile"] == NO_ACCOUNT:
        raise SystemExit(f"Video '{video_id}' has no account (profile 'none'), so it can't be queued")
    files = media_files(v)
    data, new_media = video_json(v, files, old)
    if runner:   # e.g. "actions": post.yml posts it from now on (stop the old scheduled task first)
        data["runner"] = runner
    warn = [f"{n} is {p.stat().st_size / 1e6:.0f} MB (over 50 MB GitHub warns)" for n, p in files.items()
            if p.stat().st_size > WARN_BYTES]
    out = {"video": video_id, "files": {n: str(p) for n, p in files.items()}, "media_moves": new_media,
           "json": str(path.relative_to(repo)), "warnings": warn}
    if dry_run:
        return out
    if push and new_media:
        out["inbox_commit"] = push_inbox(repo, video_id, files, remote)
    store.save_json(path, data)
    if push:
        out["pushed_main"] = push_main(repo, path, f"handoff {video_id}", remote, branch)
    return out


def upcoming_ids():
    """Queued (autopilot) videos whose slot is today or later and that still miss a platform."""
    now = store.now_local()
    ids = []
    for v in store.repo_videos().values():
        slot = store.parse_slot(v.get("scheduled"))
        if not v.get("autopilot") or v.get("status") == "posted" or not slot or slot.date() < now.date():
            continue
        try:
            _, ch = store.channel_for_profile(v["profile"])
        except SystemExit:
            continue
        pub = v.get("publish", {})
        allowed = v.get("autopilot_platforms") or ch.get("platforms", [])
        from .cli import DONE
        if any(pub.get(p, {}).get("status") not in DONE for p in allowed):
            ids.append(v["id"])
    return ids


def verify(all_videos=False):
    """Queued videos whose handed-over copy is not the file now in project files (2026-12-15: ten
    Kiki Tells posts were queued with the old voice after the files in ready/ were replaced).
    Compares size first and sha256 only when the sizes match. Run it where project files are
    visible, after any re-render and in the daily runway check."""
    out = {"checked": 0, "stale": [], "no_local_file": []}
    for vid, v in sorted(store.repo_videos().items()):
        media = v.get("media") or {}
        if not media.get("files") or (not all_videos and v.get("status") in ("posted", "dropped")):
            continue
        for key, role in (("file", "video"), ("file_tiktok", "tiktok")):
            if not v.get(key):
                continue
            rel = next((f for f in media["files"].values() if f.get("role", "video") == role), None)
            if key == "file" and rel is None:   # pending handoffs have no role yet: one file = the video
                rel = next(iter(media["files"].values()))
            if rel is None:
                continue
            local = store.ROOT / v[key]
            if not local.is_file():
                out["no_local_file"].append({"video": vid, "file": v[key]})
                continue
            out["checked"] += 1
            size = local.stat().st_size
            if size != rel.get("size") or (rel.get("sha256") and sha256(local) != rel["sha256"]):
                out["stale"].append({"video": vid, "slot": v.get("scheduled"), "status": v.get("status"),
                                     "file": v[key], "local_size": size, "queued_size": rel.get("size"),
                                     "fix": f"python3 -m autopilot.handoff {vid}"})
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video", nargs="?")
    ap.add_argument("--verify", action="store_true",
                    help="list queued videos whose handed-over copy differs from the file in project files")
    ap.add_argument("--upcoming", action="store_true",
                    help="every queued video not yet posted on all its platforms (hand the files over again)")
    ap.add_argument("--from", dest="entry", metavar="FILE.json",
                    help="the video's entry (new video, or changed fields of an existing one)")
    ap.add_argument("--dry-run", action="store_true", help="check files and show what would happen")
    ap.add_argument("--no-push", action="store_true", help="only write data/videos/<id>.json")
    ap.add_argument("--remote", default="origin")
    ap.add_argument("--branch", default="main")
    ap.add_argument("--runner", help="'actions': let GitHub Actions post.yml post this video")
    a = ap.parse_args(argv)
    if a.verify:
        out = verify()
        print(json.dumps(out, ensure_ascii=False, indent=2))
        if out["stale"]:
            raise SystemExit(f"{len(out['stale'])} queued video(s) hold an outdated file: hand them over again")
        return
    if a.upcoming:
        out = []
        for vid in upcoming_ids():
            try:
                out.append(handoff(vid, a.dry_run, not a.no_push, a.remote, a.branch, a.runner))
            except SystemExit as e:
                out.append({"video": vid, "error": str(e)})
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return
    if not a.video:
        raise SystemExit("give a video id or --upcoming")
    entry = store.load_json(a.entry) if a.entry else None
    if a.entry and entry is None:
        raise SystemExit(f"No file {a.entry}")
    out = handoff(a.video, a.dry_run, not a.no_push, a.remote, a.branch, a.runner, entry)
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
