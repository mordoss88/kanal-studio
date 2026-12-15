#!/usr/bin/env python3
"""Copy the repo's code over the running copy in project files, so the two never drift again.

  python3 tools/sync_running_copy.py            # show what would change
  python3 tools/sync_running_copy.py --apply    # copy

The repo is the only place code is edited. The running copy (/mnt/project-files/tools/autopilot)
exists because older threads, skills and helper scripts call it by path. This copies code and
config from a clean checkout of main and never touches secrets/, state/, data/, runs.log or
anything else that exists only there. It writes VERSION with the commit it came from.
(2026-12-15 audit: the running copy was missing 9 modules and the YouTube public fix.)
"""
import argparse
import filecmp
import shutil
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEST = Path("/mnt/project-files/tools/autopilot")
DIRS = ["autopilot", "docs", "netlify", "site", "tests", "tools", ".github"]
FILES = ["README.md", "channels.json", "playlists.json", "material.json", "handoff.py", "yt_one.py",
         "yt_drama.py", "fb_photo.py", "photo_posts.json", "kit.json", ".gitignore"]
SKIP_PARTS = {"__pycache__", ".pytest_cache"}


def sources():
    for d in DIRS:
        for f in sorted((REPO / d).rglob("*")):
            if f.is_file() and not SKIP_PARTS & set(f.parts):
                yield f
    for name in FILES:
        if (REPO / name).is_file():
            yield REPO / name


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--dest", default=str(DEST))
    ap.add_argument("--allow-dirty", action="store_true", help="sync even if the checkout is not a clean main")
    a = ap.parse_args()
    dest = Path(a.dest)
    git = lambda *x: subprocess.run(["git", "-C", str(REPO), *x], capture_output=True, text=True).stdout.strip()
    head, dirty = git("rev-parse", "HEAD"), git("status", "--porcelain")
    on_main = head == git("rev-parse", "origin/main")
    if (dirty or not on_main) and not a.allow_dirty:
        raise SystemExit("Sync only from a clean checkout of origin/main (git fetch origin main && "
                         "git checkout origin/main), or pass --allow-dirty")
    new, changed = [], []
    for src in sources():
        rel = src.relative_to(REPO)
        out = dest / rel
        if not out.exists():
            new.append(rel)
        elif not filecmp.cmp(src, out, shallow=False):
            changed.append(rel)
        else:
            continue
        if a.apply:
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, out)
    if a.apply:
        (dest / "VERSION").write_text(f"{head}\nsynced from mordoss88/kanal-studio by tools/sync_running_copy.py\n")
    print(f"{'Copied' if a.apply else 'Would copy'}: {len(new)} new, {len(changed)} changed -> {dest} (commit {head[:7]})")
    for rel in new:
        print("  new     ", rel)
    for rel in changed:
        print("  changed ", rel)


if __name__ == "__main__":
    main()
