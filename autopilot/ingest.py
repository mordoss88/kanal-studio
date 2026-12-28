"""Move handed-over videos from the media-inbox branch to Releases (runs in ingest.yml).

  python3 -m autopilot.ingest [--dry-run]

For every inbox/<id>/<file> on media-inbox whose data/videos/<id>.json exists:
upload the file as an asset of Release media-<id> (created if missing), write the
asset ids/URLs into the json (media.status = "ready"), commit + push main, then
replace media-inbox with a parentless commit holding only what is left, so the
repo stays small. Needs GH_TOKEN/GITHUB_TOKEN with contents: write and the gh CLI.
"""
import argparse
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

from . import store
from .gitops import INBOX, build_tree, commit_tree, fetch_inbox, git, inbox_files
from .handoff import sha256


def gh(*args, check=True):
    r = subprocess.run(["gh", *args], capture_output=True, text=True, check=False)
    if check and r.returncode:
        raise SystemExit(f"gh {' '.join(args[:3])} failed: {r.stderr.strip()}")
    return r.stdout if r.returncode == 0 else None


def repo_slug():
    return os.environ["GITHUB_REPOSITORY"]


def release(tag, title):
    """Release JSON for tag, created (on the default branch) if missing."""
    slug = repo_slug()
    out = gh("api", f"repos/{slug}/releases/tags/{tag}", check=False)
    if out is None:
        gh("release", "create", tag, "--repo", slug, "--title", title,
           "--notes", "Media for Kanal Studio video (made by ingest.yml). Do not delete while the video is queued.")
        out = gh("api", f"repos/{slug}/releases/tags/{tag}")
    return json.loads(out)


def upload(tag, local, assets):
    """Upload unless an asset with the same name and size is already there."""
    name, size = local.name, local.stat().st_size
    a = assets.get(name)
    if not (a and a["size"] == size):
        gh("release", "upload", tag, str(local), "--repo", repo_slug(), "--clobber")
        assets = {x["name"]: x for x in release(tag, tag)["assets"]}
        a = assets[name]
    return {"asset_id": a["id"], "name": a["name"], "size": a["size"], "api_url": a["url"],
            "download_url": a["browser_download_url"]}


def handed_over_again(v, files):
    """True if the entry on main names other content for a file we just ingested: the video was
    handed over again meanwhile (or its json is still on the way), so our copy is not the one wanted."""
    listed = (v.get("media") or {}).get("files") or {}
    return any((listed.get(n) or {}).get("sha256", f["sha256"]) != f["sha256"] for n, f in files.items())


def record_media(repo, media, remote="origin", branch="main", tries=8):
    """Write {id: media fields} into data/videos/<id>.json on main, in one commit. Returns (recorded, superseded) ids.
    Every try starts from the newest main and only sets "media", so an edit made meanwhile is kept and there is
    nothing to rebase. 2026-12-28: ta-zmaj142 was handed over twice in 33 s; rebasing our json onto the second
    handover conflicted 8 times and the run failed. Now such a video is left to the run its second handover started."""
    ref = f"refs/remotes/{remote}/{branch}"
    for i in range(tries):
        git(repo, "fetch", remote, f"+refs/heads/{branch}:{ref}")
        tip = git(repo, "rev-parse", ref)
        recorded, superseded = [], []
        with tempfile.TemporaryDirectory() as tmp:
            add = {}
            for vid, m in media.items():
                rel = store.video_file(vid).relative_to(repo).as_posix()
                text = git(repo, "show", f"{tip}:{rel}", check=False)
                v = json.loads(text) if text else None
                if v is None or handed_over_again(v, m["files"]):
                    superseded.append(vid)
                    continue
                v["media"] = {**(v.get("media") or {}), **m}
                local = Path(tmp) / f"{vid}.json"
                store.save_json(local, v)
                add[rel] = local
                recorded.append(vid)
            if not recorded:
                return recorded, superseded
            msg = f"ingest {recorded[0]}: media in release" if len(recorded) == 1 else \
                f"ingest {len(recorded)} videos: media in release\n\n" + "\n".join(recorded)
            c = commit_tree(repo, build_tree(repo, tip, add=add), msg, parent=tip)
        if git(repo, "push", remote, f"{c}:refs/heads/{branch}", check=False) is not None:
            return recorded, superseded
        if i + 1 < tries:
            time.sleep(2 * (i + 1))
    raise SystemExit(f"Could not push {', '.join(media)} to {branch} after {tries} tries")


def ingest(dry_run=False, remote="origin", branch="main"):
    repo = store.DATA.parent
    tip = fetch_inbox(repo, remote)
    pending = inbox_files(repo, tip)
    out = {"inbox": tip, "done": [], "waiting": []}
    if not pending:
        return out
    media = {}
    with tempfile.TemporaryDirectory() as tmp:
        for vid, paths in sorted(pending.items()):
            jpath = store.video_file(vid) if store.VIDEO_ID.match(vid) else None
            v = store.load_json(jpath) if jpath else None
            if not v:
                out["waiting"].append({"video": vid, "reason": "no data/videos json on main yet"})
                continue
            if dry_run:
                out["done"].append({"video": vid, "files": paths})
                continue
            locals_ = {}
            for p in paths:
                local = Path(tmp) / vid / Path(p).name
                local.parent.mkdir(parents=True, exist_ok=True)
                with open(local, "wb") as f:
                    subprocess.run(["git", "-C", str(repo), "cat-file", "blob", f"{tip}:{p}"], stdout=f, check=True)
                locals_[local.name] = (local, sha256(local))
            # The file is pushed before its json: don't replace the Release asset main still points at.
            if handed_over_again(v, {n: {"sha256": s} for n, (_, s) in locals_.items()}):
                out["waiting"].append({"video": vid, "reason": "its json on main is for another file; the next run takes it"})
                continue
            tag = (v.get("media") or {}).get("release") or f"media-{vid}"
            rel = release(tag, f"media {vid}")
            assets = {a["name"]: a for a in rel["assets"]}
            files = {}
            for local, digest in locals_.values():
                info = upload(tag, local, assets)
                info["sha256"] = digest
                info["role"] = "tiktok" if local.stem.endswith("-tiktok") else "video"
                files[local.name] = info
            media[vid] = {"status": "ready", "release": tag, "files": files,
                          "ingested": store.now_local().strftime("%Y-%m-%d %H:%M")}
            out["done"].append({"video": vid, "release": tag, "files": sorted(files)})
    if dry_run or not media:
        return out
    # One commit and one push for all videos (2026-12-13): fewer pushes, fewer races with a batch handoff.
    _, superseded = record_media(repo, media, remote, branch)
    out["done"] = [d for d in out["done"] if d["video"] not in superseded]
    out["waiting"] += [{"video": vid, "reason": "handed over again meanwhile; the next run takes the new file"}
                       for vid in superseded]
    done_paths = [p for d in out["done"] for p in pending[d["video"]]]
    if not done_paths:
        return out
    # Reset the inbox: a parentless commit with only the files not handled yet.
    tree = build_tree(repo, tip, remove=done_paths)
    c = commit_tree(repo, tree, "media-inbox (emptied by ingest)")
    ok = git(repo, "push", f"--force-with-lease=refs/heads/{INBOX}:{tip}", remote, f"{c}:refs/heads/{INBOX}", check=False)
    out["inbox_reset"] = ok is not None   # False: a new handoff arrived; the next run cleans up
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    print(json.dumps(ingest(a.dry_run), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
