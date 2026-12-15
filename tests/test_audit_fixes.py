"""Offline tests for the 2026-12-15 audit fixes: stale queue copies, overdue watchdog, login check,
default network timeout."""
import hashlib
import os
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

import _env  # noqa: F401  (test env before autopilot)

import requests

from autopilot import alerts, handoff, store


class Fixes(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.root, self.data = self.tmp / "project", self.tmp / "data"
        (self.root / "ready").mkdir(parents=True)
        for name, val in (("ROOT", self.root), ("DATA", self.data), ("VIDEOS_DIR", self.data / "videos"),
                          ("TRACKER", self.root / "tracker" / "tracker.json"),
                          ("TRACKER_EXTRA", self.data / "tracker_extra.json"),
                          ("SECRETS", self.tmp / "tokens.json")):
            p = mock.patch.object(store, name, val); p.start(); self.addCleanup(p.stop)

    def video(self, vid, body=b"new cut", queued=None, **extra):
        (self.root / "ready" / f"{vid}.mp4").write_bytes(body)
        queued = body if queued is None else queued
        v = {"id": vid, "profile": "istorija", "file": f"ready/{vid}.mp4", "caption": "c", "status": "scheduled",
             "autopilot": True, "runner": "actions",
             "media": {"status": "ready", "files": {f"{vid}.mp4": {
                 "role": "video", "size": len(queued), "sha256": hashlib.sha256(queued).hexdigest()}}}, **extra}
        store.save_json(store.video_file(vid), v)
        return v

    def test_verify_finds_replaced_file(self):
        self.video("same")
        self.video("resized", body=b"deeper voice, longer", queued=b"old voice")
        self.video("samesize", body=b"AAAA", queued=b"BBBB")
        self.video("done", body=b"x", queued=b"yy", status="posted")
        out = handoff.verify()
        self.assertEqual(sorted(s["video"] for s in out["stale"]), ["resized", "samesize"])
        self.assertEqual(out["checked"], 3)
        with self.assertRaises(SystemExit):
            handoff.main(["--verify"])

    def test_verify_clean_queue_passes(self):
        self.video("same")
        handoff.main(["--verify"])

    def test_overdue_rows(self):
        now = store.now_local()
        slot = lambda **kw: (now - timedelta(**kw)).strftime("%Y-%m-%d %H:%M CET")
        self.video("late", scheduled=slot(hours=2), autopilot_platforms=["instagram", "facebook", "tiktok"],
                   publish={"instagram": {"status": "published"}})
        self.video("fresh", scheduled=slot(minutes=20), autopilot_platforms=["instagram"])
        self.video("done", scheduled=slot(hours=5), autopilot_platforms=["facebook"],
                   publish={"facebook": {"status": "published"}})
        self.video("held", scheduled=slot(hours=5), autopilot_platforms=["facebook"], status="hold")
        self.video("old", scheduled=slot(days=6), autopilot_platforms=["facebook"])
        self.video("other-runner", scheduled=slot(hours=5), autopilot_platforms=["facebook"], runner=None)
        rows = alerts.overdue_rows(now)
        self.assertEqual(rows, [{"video": "late", "slot": slot(hours=2), "missing": ["facebook"]}])

    def test_overdue_opens_and_closes_issue(self):
        seen = []
        with mock.patch.object(alerts, "report", lambda *a: seen.append(a) or {}):
            alerts.overdue()
            self.assertEqual(seen[-1][0], "alert-overdue"); self.assertFalse(seen[-1][3])
            now = store.now_local()
            self.video("late", scheduled=(now - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M CET"),
                       autopilot_platforms=["facebook"])
            alerts.overdue()
            self.assertTrue(seen[-1][3]); self.assertIn("late", seen[-1][2])

    def test_token_rows_report_dead_login(self):
        store.save_json(store.SECRETS, {"apps": {}, "accounts": {
            "meta:a": {"page_id": "1", "page_token": "good"}, "meta:b": {"page_id": "2", "page_token": "dead"},
            "tiktok:a": {"refresh_token": "never-called"}}})

        class R:
            def __init__(self, d): self.d = d
            def json(self): return self.d
        def fake_get(url, params=None, **kw):
            return R({"name": "Page"} if params["access_token"] == "good" else {"error": {"message": "expired"}})
        with mock.patch.object(requests, "get", fake_get):
            rows = alerts.token_rows()
        self.assertEqual([(r["login"], r["ok"]) for r in rows], [("meta:a", True), ("meta:b", False)])

    def test_pull_results_into_tracker(self):
        from autopilot import reconcile
        legacy = [{"id": "a", "status": "scheduled", "caption": "tracker caption",
                   "publish": {"youtube": {"status": "scheduled", "id": "yt-new"}}},
                  {"id": "only-tracker", "status": "ready"}]
        repo = {"a": {"id": "a", "status": "posted", "posted": "2026-12-14 19:31 CET", "runner": "actions",
                      "caption": "repo caption", "media": {"status": "ready"},
                      "publish": {"youtube": {"status": "scheduled", "id": "yt-old"},
                                  "instagram": {"status": "published", "id": "ig"},
                                  "facebook": {"status": "error"}}}}
        self.assertEqual(reconcile.pull_results(legacy, repo), ["a"])
        a = legacy[0]
        self.assertEqual((a["status"], a["runner"], a["caption"]), ("posted", "actions", "tracker caption"))
        self.assertEqual(a["publish"]["youtube"]["id"], "yt-new")      # tracker's finished result is kept
        self.assertEqual(a["publish"]["instagram"]["id"], "ig")
        self.assertNotIn("facebook", a["publish"])                     # errors are not copied
        self.assertEqual(reconcile.pull_results(legacy, repo), [])     # second run changes nothing

    def test_workflows_keep_runner_context_out_of_job_env(self):
        import re
        for wf in (Path(__file__).resolve().parent.parent / ".github" / "workflows").glob("*.yml"):
            text = wf.read_text()
            head = text.split("    steps:")[0]
            self.assertNotRegex(head, re.compile(r"\$\{\{\s*runner\."), f"{wf.name}: runner context in job-level env")

    def test_default_timeout(self):
        seen = {}
        class Adapter(requests.adapters.BaseAdapter):
            def send(self, request, timeout=None, **kw):
                seen["timeout"] = timeout
                r = requests.Response(); r.status_code = 200; r._content = b"{}"; r.request = request
                return r
            def close(self): pass
        s = requests.Session(); s.mount("https://", Adapter())
        s.get("https://example.invalid/")
        self.assertEqual(seen["timeout"], 120)
        s.get("https://example.invalid/", timeout=5)
        self.assertEqual(seen["timeout"], 5)


if __name__ == "__main__":
    unittest.main()
