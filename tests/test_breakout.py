"""Offline test of autopilot.breakout: per account+platform baselines, levels, de-duplication."""
import unittest
from datetime import datetime, timedelta, timezone

import _env  # noqa: F401  (test env before autopilot)

from autopilot import breakout

NOW = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)


def post(i, hours_ago, views, likes=None, **kw):
    at = (NOW - timedelta(hours=hours_ago)).strftime("%Y-%m-%dT%H:%M:%S+0000")
    return {"id": str(i), "caption": f"Video {i}", "at": at, "views": views,
            "likes": likes if likes is not None else views // 50, "comments": 0, **kw}


def stats(**plats):
    return {"channels": {"istorija": plats}}


class Breakout(unittest.TestCase):
    def peers(self, views=1000, start=1):
        return [post(start + k, 48 + 24 * k, views) for k in range(8)]

    def test_lifetime_fallback_and_once(self):
        out = stats(instagram=[post(99, 6, 1600)] + self.peers())
        hist = {}
        breakout.update_history(hist, out, NOW)
        found = breakout.check(out, hist, NOW)
        self.assertEqual([(f["id"], f["level"], f["basis"]) for f in found], [("99", "breakout", "lifetime")])
        self.assertEqual(out["channels"]["istorija"]["instagram"][0]["hot"]["level"], "breakout")
        self.assertEqual(breakout.check(out, hist, NOW), [])           # not alerted twice
        out["channels"]["istorija"]["instagram"][0]["views"] = 6000     # ...but again when it goes viral
        self.assertEqual([f["level"] for f in breakout.check(out, hist, NOW)], ["viral"])

    def test_other_account_or_platform_never_the_baseline(self):
        # 1,600 views is huge on Instagram (peers 1,000) but nothing on Facebook (peers 40,000)
        out = stats(instagram=[post(99, 6, 1600)] + self.peers(),
                    facebook=[post(199, 6, 1600)] + self.peers(40000, 100))
        out["channels"]["lovelies"] = {"instagram": [post(299, 6, 1600)] + self.peers(10, 200)}
        found = breakout.check(out, {}, NOW)
        self.assertEqual(sorted((f["channel"], f["platform"], f["id"]) for f in found),
                         [("istorija", "instagram", "99"), ("lovelies", "instagram", "299")])

    def test_same_age_history(self):
        # peers had ~200 views at 6 h and 1,000 now: 700 at 6 h is 3.5x usual, though below the lifetime median
        hist = {"videos": {f"istorija|youtube|{k}": [[1, 50], [6, 200], [24, 600], [200, 1000]] for k in range(1, 9)}}
        out = stats(youtube=[post(99, 6, 700, privacy="public")] + [dict(p, privacy="public") for p in self.peers()])
        found = breakout.check(out, hist, NOW)
        self.assertEqual((found[0]["basis"], found[0]["x"], found[0]["level"]), ("same age", 3.5, "breakout"))

    def test_skips_scheduled_private_tiny_and_thin(self):
        later = (NOW + timedelta(hours=5)).isoformat()
        out = stats(instagram=[post(1, 6, 50000, publish_at=later), post(2, 6, 90)] + self.peers(10),
                    youtube=[post(3, 6, 50000, privacy="private")] + [dict(p, privacy="public") for p in self.peers()],
                    tiktok=[post(4, 6, 50000)] + self.peers()[:3])
        self.assertEqual(breakout.check(out, {}, NOW), [])

    def test_loved(self):
        out = stats(instagram=[post(99, 10, 800, likes=120)] + self.peers())   # 15% vs usual 2%
        found = breakout.check(out, {}, NOW)
        self.assertTrue(found[0]["loved"]); self.assertIsNone(found[0]["level"])
        self.assertIn("engagement 15.0%", breakout.text(found)[0])

    def test_history_points_and_interpolation(self):
        hist, out = {}, stats(instagram=[post(1, 3, 100)])
        breakout.update_history(hist, out, NOW)
        breakout.update_history(hist, stats(instagram=[post(1, 3, 120)]), NOW + timedelta(minutes=30))
        breakout.update_history(hist, stats(instagram=[post(1, 3, 200)]), NOW + timedelta(hours=1))
        self.assertEqual([p[1] for p in hist["videos"]["istorija|instagram|1"]], [120, 200])
        self.assertEqual(breakout.views_at([[1, 100], [3, 300]], 2), 200)
        self.assertIsNone(breakout.views_at([[10, 100]], 2))



class HoldLastGood(unittest.TestCase):
    def test_meta_zeros_keep_last_good(self):
        out = stats(facebook=[post(1, 50, 0, likes=254), post(2, 10, 3000), post(3, 5, None, likes=0)])
        prev = stats(facebook=[post(1, 49, 34000, likes=250), post(2, 9, 2000)])
        hist = {"videos": {"istorija|facebook|3": [[1, 40], [2, 90]]}}
        n = breakout.hold_last_good(out, hist, prev)
        rows = {r["id"]: r for r in out["channels"]["istorija"]["facebook"]}
        self.assertEqual(n, 2)
        self.assertEqual((rows["1"]["views"], rows["1"]["likes"], rows["1"].get("stale")), (34000, 254, True))
        self.assertEqual((rows["2"]["views"], rows["2"].get("stale")), (3000, None))   # real growth untouched
        self.assertEqual(rows["3"]["views"], 90)                                      # None -> history

    def test_no_previous_data(self):
        out = stats(instagram=[post(1, 5, 10)])
        self.assertEqual(breakout.hold_last_good(out, {}, None), 0)

    def test_daily_totals(self):
        out = stats(instagram=[post(1, 30, 1000, likes=40), post(2, 5, 500, likes=10),
                               post(3, -5, 0, publish_at="2026-12-09T17:00:00+00:00")])
        out["followers"] = {"istorija": {"instagram": 2100, "tiktok": 76}}
        hist = {}
        breakout.update_daily(hist, out, NOW)
        self.assertEqual(hist["daily"]["2026-12-09"]["istorija"], {"instagram": [2100, 1500, 50, 0], "tiktok": [76, 0, 0, 0]})
        self.assertIs(out["daily"], hist["daily"])
        # history.json lost: last stats.json's copy brings the old days back
        breakout.update_daily({}, out, NOW + timedelta(days=1), prev_daily={"2026-12-01": {"x": {}}})
        self.assertEqual(sorted(out["daily"]), ["2026-12-01", "2026-12-10"])

if __name__ == "__main__":
    unittest.main()
