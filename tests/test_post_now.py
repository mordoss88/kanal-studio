"""2026-12-16 (Milos: "post it and download it button for planned videos"): the Planned card's Post it
posts one queued video right away (cli.post_now via post.yml input post_now), Download gets its mp4."""
import json
import subprocess
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

import _env  # noqa: F401

from autopilot import cli, publish_stats as ps, store

ROOT = Path(__file__).resolve().parent.parent
MEDIA = {"status": "ready", "release": "media-x", "files": {"x.mp4": {
    "asset_id": 884030701, "name": "x.mp4", "size": 32677672, "role": "video",
    "api_url": "https://api.github.com/repos/mordoss88/kanal-studio/releases/assets/884030701"}}}


class PostNow(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for name, val in (("ROOT", self.tmp / "project"), ("DATA", self.tmp / "data"),
                          ("VIDEOS_DIR", self.tmp / "data" / "videos"),
                          ("TRACKER", self.tmp / "project" / "tracker" / "tracker.json"),
                          ("TRACKER_EXTRA", self.tmp / "data" / "tracker_extra.json"),
                          ("RUNLOG", self.tmp / "data" / "state" / "runs.log")):
            p = mock.patch.object(store, name, val); p.start(); self.addCleanup(p.stop)
        p = mock.patch.dict("os.environ", {"AUTOPILOT_RUNNER": "actions", "AUTOPILOT_NO_STORIES": "1"})
        p.start(); self.addCleanup(p.stop)
        self.now = store.now_local().replace(second=0, microsecond=0)

    def video(self, vid, hours=5, **extra):
        v = {"id": vid, "profile": "istorija", "title": vid.upper(), "status": "scheduled", "autopilot": True,
             "runner": "actions", "caption": "Opis", "media": MEDIA,
             "scheduled": (self.now + timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M CET"), **extra}
        store.save_json(store.video_file(vid), v)
        return v

    def fake_post(self, calls):
        def post(vid, only=None, dry_run=False, **k):
            calls.append((vid, set(only or ()), dry_run))
            res = {p: {"status": "published"} for p in only}
            for p, r in res.items():
                store.record_publish(vid, p, r)
            return {"results": res}
        return post

    def test_posts_missing_platforms_now_and_marks_posted(self):
        self.video("a", autopilot_platforms=["instagram", "facebook"], publish={"facebook": {"status": "published"}})
        calls = []
        with mock.patch.object(cli, "post", self.fake_post(calls)), mock.patch.object(cli, "_after_posting"):
            d = cli.post_now("a")
        self.assertEqual(calls, [("a", {"instagram"}, False)])
        self.assertEqual(d["results"], {"instagram": "published"})
        self.assertEqual(store.find_video("a")["status"], "posted")
        self.assertIn('"video": "a"', store.RUNLOG.read_text())

    def test_scheduled_youtube_is_made_public(self):
        self.video("y", autopilot_platforms=["youtube"], publish={"youtube": {"status": "scheduled", "id": "YT1"}})
        calls = []
        with mock.patch.object(cli, "post", self.fake_post(calls)), mock.patch.object(cli, "_after_posting"), \
                mock.patch("autopilot.publishers.youtube._access_token", return_value=("tok", "T")), \
                mock.patch("autopilot.publishers.youtube.make_public", return_value=True) as mp:
            d = cli.post_now("y")
        mp.assert_called_once_with("tok", "YT1")
        self.assertEqual(calls, [])     # nothing else to post: post() is not even called (only=set() = all!)
        self.assertEqual(d["results"], {"youtube": "published"})
        v = store.find_video("y")
        self.assertEqual((v["publish"]["youtube"]["status"], v["status"]), ("published", "posted"))

    def test_refuses_other_runner_posted_and_done(self):
        self.video("pc", runner=None)
        self.video("old", status="posted")
        self.video("done", autopilot_platforms=["instagram"], publish={"instagram": {"status": "published"}})
        for vid in ("pc", "old", "done"):
            with self.assertRaises(SystemExit):
                cli.post_now(vid)

    def test_dry_run_changes_nothing(self):
        self.video("d", autopilot_platforms=["instagram"])
        calls = []
        with mock.patch.object(cli, "post", lambda vid, only=None, dry_run=False, **k:
                               calls.append(dry_run) or {"results": {p: {"status": "dry-run"} for p in only}}):
            cli.post_now("d", dry_run=True)
        self.assertEqual(calls, [True])
        self.assertEqual(store.find_video("d")["status"], "scheduled")

    def test_planned_cards_carry_buttons(self):
        self.video("q")
        self.video("pc", runner=None)
        self.video("bare", media=None)
        self.video("idea", status="idea")
        got = {x["id"]: (x.get("dl", {}).get("asset"), x.get("can_post")) for x in ps.build_planned(self.now)}
        self.assertEqual(got["q"], (884030701, True))
        self.assertEqual(got["pc"], (884030701, None))   # download yes, Post it only for the Actions runner
        self.assertEqual(got["bare"], (None, None))
        self.assertEqual(got["idea"], (884030701, None))  # no slot: download only


class Workflow(unittest.TestCase):
    def test_post_yml_wires_post_now(self):
        y = (ROOT / ".github" / "workflows" / "post.yml").read_text()
        self.assertIn("post_now:", y)
        self.assertIn('--now "$NOW_ID" --live', y)
        self.assertIn("format('post now {0}', inputs.post_now)", y)   # post-now.js finds its run by this title

    def test_functions_load(self):
        for f in ("post-now.js", "video.js"):
            subprocess.run(["node", "-e", f"require({json.dumps(str(ROOT / 'netlify' / 'functions' / f))})"], check=True)


if __name__ == "__main__":
    unittest.main()
