"""Offline test of autopilot.alerts: issue open/comment/close logic with a fake gh api."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _env  # noqa: F401  (test env before autopilot)

from autopilot import alerts, comments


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
        alerts.report("alert-runway", "Runway low", "x", True)
        self.assertEqual(self.calls[-1][2]["labels"], ["alert-runway"])
        alerts.report("alert-runway", "Runway low", "y", True)
        self.assertTrue(any(c[1].endswith("/issues/7/comments") for c in self.calls))
        alerts.report("alert-runway", "", "", False)
        self.assertEqual(self.calls[-1][2], {"state": "closed"})
        n = len(self.calls); alerts.report("alert-runway", "", "", False)
        self.assertEqual(len(self.calls), n + 1)   # only the lookup, nothing to close

    def test_runway_text(self):
        lines = alerts.runway_text({"low": [{"profile": "P", "platform": "instagram", "days_left": 1, "last": "2026-12-07"}],
                                    "material_low": [{"profile": "P", "total_days": 2, "ask": "scan"}], "errors": ["e"]})
        self.assertEqual(len(lines), 3)
        self.assertIn("1 days left", lines[0])

    def test_comments_listed_once(self):
        state = Path(tempfile.mkdtemp()) / "seen.json"
        rows = [{"page": "istorija", "platform": "facebook", "id": "c1", "post": "Post", "text": "Bravo", "time": "1", "ours": False}]
        with mock.patch.object(comments, "STATE", state), mock.patch.object(comments, "collect", lambda: rows):
            out, res = alerts.comments()
            self.assertEqual(res["count"], 1)
            self.assertIn("c1", self.calls[-1][2]["body"])
            out, res = alerts.comments()
            self.assertEqual(res["count"], 0)


if __name__ == "__main__":
    unittest.main()
