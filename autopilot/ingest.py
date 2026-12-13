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
from pathlib import Path

from . import store
from .gitops import INBOX, build_tree, commit_tree, fetch_inbox, git, inbox_files
from .handoff import push_main, sha256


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


def ingest(dry_run=False, remote="origin", branch="main"):
    repo = store.DATA.parent
    tip = fetch_inbox(repo, remote)
    pending = inbox_files(repo, tip)
    out = {"inbox": tip, "done": [], "waiting": []}
    if not pending:
        return out
    done_paths = []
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
            tag = (v.get("media") or {}).get("release") or f"media-{vid}"
            rel = release(tag, f"media {vid}")
            assets = {a["name"]: a for a in rel["assets"]}
            files = {}
            for p in paths:
                local = Path(tmp) / vid / Path(p).name
                local.parent.mkdir(parents=True, exist_ok=True)
                with open(local, "wb") as f:
                    subprocess.run(["git", "-C", str(repo), "cat-file", "blob", f"{tip}:{p}"], stdout=f, check=True)
                info = upload(tag, local, assets)
                info["sha256"] = sha256(local)
                info["role"] = "tiktok" if Path(p).stem.endswith("-tiktok") else "video"
                files[local.name] = info
            v = store.load_json(jpath)  # re-read: keep anything written meanwhile
            v["media"] = {**(v.get("media") or {}), "status": "ready", "release": tag, "files": files,
                          "ingested": store.now_local().strftime("%Y-%m-%d %H:%M")}
            store.save_json(jpath, v)
            done_paths += paths
            out["done"].append({"video": vid, "release": tag, "files": sorted(files)})
    if dry_run or not done_paths:
        return out
    # One commit and one push for all videos (2026-12-13): fewer pushes, fewer races with a batch handoff.
    vids = [item["video"] for item in out["done"]]
    msg = f"ingest {vids[0]}: media in release" if len(vids) == 1 else \
        f"ingest {len(vids)} videos: media in release\n\n" + "\n".join(vids)
    push_main(repo, [store.video_file(v) for v in vids], msg, remote, branch)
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
