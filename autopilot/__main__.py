import os
import sys

from . import store

if not store.VIDEOS_DIR.is_dir() and (store.TOOL_DIR / "VERSION").exists() and not os.environ.get("KANAL_FRESH_RUN"):
    # The code copy in project files has no video list (videos live only in the repo, 2026-12-16).
    # Old scheduled tasks still call `cd /mnt/project-files/tools/autopilot && python3 -m autopilot ...`:
    # hand the command to tools/fresh.sh, which runs it from a fresh checkout of main (read-only commands).
    os.environ["KANAL_FRESH_RUN"] = "1"
    os.execvp("bash", ["bash", str(store.TOOL_DIR / "tools" / "fresh.sh"), *sys.argv[1:]])

from .cli import main

main()
