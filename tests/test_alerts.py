"""Offline test of autopilot.alerts: issue open/comment/close logic with a fake gh api."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _env  # noqa: F401  (test env before autopilot)

from autopilot import actions_post, alerts, cli, comments


class Alerts(unittest.TestCase):
    def setUp(self):
        self.calls, self.issues = [], []
        def fake(path, method="GET", **f):
            self.calls.append((method, path, f))
            if method == "GET":
                return [{"number": n} for n in self.issues]
            if method == "POST" and path.endswith("/issues"):
                self.issues.append(7); return {"number": 7}
            if f.get("state") == "closed":
                self.issues.clear()
            return {}
        p = mock.patch.object(alerts, "gh_api", fake); p.start(); self.addCleanup(p.stop)
        e = mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "o/r"}); e.start(); self.addCleanup(e.stop)

    def test_open_comment_close(self):
        alerts.report("alert-overdue", "Overdue", "x", True)
        self.assertEqual(self.calls[-1][2]["labels"], ["alert-overdue"])
        alerts.report("alert-overdue", "Overdue", "y", True)
        self.assertTrue(any(c[1].endswith("/issues/7/comments") for c in self.calls))
        alerts.report("alert-overdue", "", "", False)
        self.assertEqual(self.calls[-1][2], {"state": "closed"})
        n = len(self.calls); alerts.report("alert-overdue", "", "", False)
        self.assertEqual(len(self.calls), n + 1)   # only the lookup, nothing to close

    def test_tiktok_inbox_names_the_video(self):
        self.issues.append(7)
        actions_post.tiktok_inbox_issue({"video": "jl-lord-kokos", "POST_THIS_TO_MILOS_IN_CHAT":
                                         cli.tiktok_message("jl-lord-kokos", "Lord Kokos", "Caption #a")})
        rename, comment = self.calls[-2:]   # renamed before the comment, whose email takes the title as subject
        self.assertEqual(rename[2], {"title": "TikTok inbox: Lord Kokos"})
        self.assertTrue(comment[1].endswith("/issues/7/comments"))
        self.assertIn("Caption #a", comment[2]["body"])
        actions_post.tiktok_inbox_issue({"video": "x1", "POST_THIS_TO_MILOS_IN_CHAT": cli.tiktok_message("x1", None, "c")})
        self.assertEqual(self.calls[-2][2], {"title": "TikTok inbox: x1"})   # no name: the id

    def test_runway_text(self):
        lines = alerts.runway_text({"low": [{"profile": "P", "platform": "instagram", "days_left": 1, "last": "2026-12-07"}],
                                    "material_low": [{"profile": "P", "total_days": 2, "ask": "scan"}], "errors": ["e"]})
        self.assertEqual(len(lines), 3)
        self.assertIn("1 days left", lines[0])

    def test_comments_listed_once(self):
        state = Path(tempfile.mkdtemp()) / "seen.json"
        rows = [{"page": "istorija", "platform": "facebook", "id": "c1", "post": "Post 🚜\n\nmore", "text": "Bravo", "time": "1", "ours": False}]
        with mock.patch.object(comments, "STATE", state), mock.patch.object(comments, "collect", lambda: rows):
            out, res = alerts.comments()
            self.assertEqual(res["count"], 1)
            self.assertIn("`c1` on _Post 🚜 more_: Bravo", self.calls[-1][2]["body"])   # on one line
            out, res = alerts.comments()
            self.assertEqual(res["count"], 0)



class GhRetry(unittest.TestCase):
    """2026-12-22: one GitHub 503 turned a stats run and a runway run red."""

    def run_api(self, method, errors):
        import types
        left = list(errors)
        def run(args, **kw):
            err = left.pop(0) if left else ""
            return types.SimpleNamespace(returncode=int(bool(err)), stderr=err, stdout="[]")
        with mock.patch.object(alerts.subprocess, "run", run), mock.patch.object(alerts.time, "sleep") as slept:
            try:
                return alerts.gh_api("x", method), slept.call_count
            except SystemExit:
                return "failed", slept.call_count

    def test_retries(self):
        self.assertEqual(self.run_api("GET", ["gh: (HTTP 503)", "gh: (HTTP 502)"]), ([], 2))
        self.assertEqual(self.run_api("GET", ["gh: (HTTP 503)"] * 9), ("failed", 3))
        self.assertEqual(self.run_api("GET", ["gh: Not Found (HTTP 404)"]), ("failed", 0))
        self.assertEqual(self.run_api("POST", ["gh: (HTTP 503)"]), ([], 1))
        self.assertEqual(self.run_api("POST", ["gh: (HTTP 502)"]), ("failed", 0))   # could open an issue twice


if __name__ == "__main__":
    unittest.main()
