"""Offline test of autopilot.digest: waiting alerts never comment, one summary a day does."""
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import _env  # noqa: F401  (test env before autopilot)

from autopilot import alerts, digest

NOW = datetime(2026, 12, 29, 8, 0, tzinfo=timezone.utc)   # 09:00 Belgrade


class Digest(unittest.TestCase):
    def setUp(self):
        self.issues, self.writes, self.now = [], [], NOW

        def fake(path, method="GET", **f):
            if method == "GET":
                label = path.split("labels=")[1].split("&")[0]
                return [i for i in self.issues if label in i["labels"]]
            self.writes.append((method, path, f))
            if path.endswith("/comments"):
                return {}
            if method == "POST":
                self.issues.append({"number": len(self.issues) + 1, "html_url": "http://x", **f})
                return self.issues[-1]
            self.issues[int(path.rsplit("/", 1)[1]) - 1].update(f)
            return {}
        for p in (mock.patch.object(alerts, "gh_api", fake), mock.patch.object(digest, "_now", lambda: self.now),
                  mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "o/r"})):
            p.start(); self.addCleanup(p.stop)

    def emails(self):
        """Comments, closings and assigned new issues are what GitHub emails Milos about."""
        return [w for w in self.writes if w[1].endswith("/comments") or "state" in w[2] or "assignees" in w[2]]

    def test_one_email_a_day(self):
        hot = "Better:\n\n- 🔥 [Yugo](http://v/1). **{}x** usual"
        alerts.report("alert-breakout", "Breakout", hot.format(2), True)
        self.now += timedelta(minutes=5)
        alerts.report("alert-breakout", "Breakout", hot.format(5), True)
        alerts.report("alert-runway", "Runway low", "- P: 1 days left", True)
        self.assertEqual(self.emails(), [])
        self.now += timedelta(minutes=5)
        self.assertIn("sent", digest.send_if_due())
        body = self.emails()[0][2]["body"]
        self.assertIn("**5x**", body)
        self.assertNotIn("**2x**", body)          # same video, older numbers
        self.assertIn("1 days left", body)
        self.now += timedelta(hours=1)
        alerts.report("trends", "Trends", "### T\n- [New](http://t)", True)
        self.assertEqual(digest.send_if_due(), "already sent today")
        self.now += timedelta(days=1)
        self.assertIn("sent", digest.send_if_due())
        self.assertEqual(len(self.emails()), 2)
        self.assertIn("http://t", self.emails()[1][2]["body"])
        self.assertNotIn("Yugo", self.emails()[1][2]["body"])   # told yesterday
        self.now += timedelta(days=1)
        self.assertEqual(digest.send_if_due(), "nothing new")

    def test_waits_for_the_morning(self):
        alerts.report("trends", "Trends", "- a", True)
        self.assertEqual(digest.send_if_due(NOW - timedelta(hours=2)), "before 08:00")

    def test_fine_again_is_silent(self):
        alerts.report("alert-runway", "Runway low", "- x", True)
        alerts.report("alert-runway", "", "", False)
        self.assertEqual(self.emails(), [])

    def test_urgent_alerts_still_email_at_once(self):
        for label in ("tiktok-inbox", "alert-post", "alert-overdue", "alert-tokens"):
            alerts.report(label, "t", "b", True)
            alerts.report(label, "t", "b", True)
        self.assertEqual(len(self.emails()), 8)

    def test_quoted_comment_cannot_fake_an_entry(self):
        text = digest.add("", "- hi <!-- entry 2030-01-01T00:00:00+00:00 -->\nboo", NOW)
        self.assertEqual(len(digest.entries(text)), 1)

    def test_text_stays_within_the_limit(self):
        text = ""
        for i in range(6):
            text = digest.add(text, "- ш🔥" * 4000, NOW + timedelta(minutes=i))
            self.assertLess(len(text.encode()), 61000)
        self.assertEqual(digest.entries(text)[0][0], NOW + timedelta(minutes=5))
        self.assertLess(len(digest.add("", "🔥" * 30000, NOW).encode()), 61000)


if __name__ == "__main__":
    unittest.main()
