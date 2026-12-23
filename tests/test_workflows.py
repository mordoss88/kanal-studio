"""Static checks of .github/workflows (2026-12-13: comments.yml failed every day because
`git add data/state` exits 1 when the path is in .gitignore)."""
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))


def ignored(path):
    """True if git ignores path (git check-ignore exits 0)."""
    return subprocess.run(["git", "-C", str(ROOT), "check-ignore", "-q", "--no-index", path],
                          capture_output=True).returncode == 0


class Workflows(unittest.TestCase):
    def test_git_add_of_ignored_path_uses_force(self):
        self.assertTrue(WORKFLOWS)
        for wf in WORKFLOWS:
            for n, line in enumerate(wf.read_text(encoding="utf-8").splitlines(), 1):
                m = re.match(r"\s*git add (.+?)\s*(#.*)?$", line)
                if not m:
                    continue
                args = m.group(1).split()
                if "-f" in args or "--force" in args:
                    continue
                for path in (a for a in args if not a.startswith("-")):
                    with self.subTest(workflow=wf.name, line=n):
                        self.assertFalse(ignored(path + "/x"), f"{wf.name}:{n} adds ignored path {path} without -f")


class Minutes(unittest.TestCase):
    """2026-12-16: free Actions minutes ran out. Keep the cheap shape of the schedules."""

    def test_stats_can_run_on_the_pc(self):
        wf = (ROOT / ".github" / "workflows" / "stats.yml").read_text(encoding="utf-8")
        self.assertIn('"self-hosted","kanal"', wf)
        self.assertIn("rm -rf secrets", wf)   # tokens never stay on the PC
        self.assertNotIn("7 5-23", wf)        # GitHub's hourly cron is gone (Netlify ticks it)


class PostSlots(unittest.TestCase):
    def test_fallback_covers_every_queued_slot_time(self):
        """2026-12-23: 12:00 posts went out at 13:00 because the fixed slot list lacked 12:00."""
        import json
        js = (ROOT / "netlify" / "functions" / "post-run.js").read_text(encoding="utf-8")
        slots = re.findall(r'"(\d\d:\d\d)"', re.search(r"POST_SLOTS = \[(.*?)\]", js).group(1))
        for ch, conf in json.loads((ROOT / "channels.json").read_text(encoding="utf-8")).get("channels", {}).items():
            for t in (conf.get("mix") or {}).get("times", []):
                self.assertIn(t, slots, f"{ch} {t}")


if __name__ == "__main__":
    unittest.main()
