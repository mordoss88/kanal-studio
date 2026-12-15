"""Offline test of publish_stats.glance: the small stats file that the Android widget reads (512 KB limit)."""
import json
import unittest

import _env  # noqa: F401  (test env before autopilot)

from autopilot import publish_stats


def big_stats(days=800, posts=400):
    """A stats.json as large as a real one after months of daily points and many posts."""
    daily = {f"2025-{1 + d // 28 % 12:02d}-{1 + d % 28:02d}-{d}": {"istorija": {"youtube": [100, d, 0, 0]}}
             for d in range(days - 2)}
    daily["2026-12-14"] = {"istorija": {"youtube": [120, 5000, 1, 1], "facebook": [40, 900, 0, 0]}}
    daily["2026-12-15"] = {"istorija": {"youtube": [125, 5600, 2, 1], "facebook": [41, 950, 0, 0]}}
    rows = [{"id": f"v{i}", "title": f"Video {i}", "caption": "x" * 500, "at": "2026-12-01T10:00:00Z",
             "views": 10, "likes": 1, "comments": 0, "url": f"https://youtube.com/shorts/v{i}"} for i in range(posts)]
    rows.append({"id": "soon", "title": "Next one", "caption": "y" * 500, "at": None, "views": 0,
                 "publish_at": "2026-12-16T17:00:00Z", "url": "https://youtube.com/shorts/soon"})
    return {"at": "2026-12-15T17:00", "channels": {"istorija": {"youtube": rows, "facebook": rows[:50]}, "kombend": {}},
            "daily": daily, "notes": [],
            "planned": [{"title": "Plan A", "channel": "Istorija bez filtera", "status": "Scheduled",
                         "when": "2026-12-17 18:00", "yt": None, "note": "", "platforms": ["youtube"]},
                        {"title": "Late", "channel": "Istorija bez filtera", "status": "Overdue",
                         "when": "2026-12-14 18:00", "yt": "soon", "note": "slot passed", "platforms": ["youtube"]},
                        {"title": "Idea", "channel": "Koma Trans", "status": "Idea", "when": "", "note": "",
                         "platforms": ["tiktok"]}]}


class Glance(unittest.TestCase):
    def test_small_and_complete(self):
        out = big_stats()
        g = publish_stats.glance(out)
        self.assertLess(len(json.dumps(g).encode()), 64 * 1024)  # far below the phone's 512 KB
        self.assertEqual(sorted(g["daily"]), ["2026-12-14", "2026-12-15"])
        self.assertEqual(g["daily"]["2026-12-15"], out["daily"]["2026-12-15"])
        self.assertEqual(g["views"], {"istorija": 400 * 10 + 50 * 10, "kombend": 0})
        self.assertEqual(sorted(g["channels"]), ["istorija", "kombend"])
        self.assertEqual([r["id"] for r in g["channels"]["istorija"]["youtube"]], ["soon"])
        self.assertEqual([p["title"] for p in g["planned"]], ["Plan A", "Late"])
        self.assertEqual(g["at"], out["at"])

    def test_empty(self):
        g = publish_stats.glance({"channels": {}})
        self.assertEqual(g, {"at": None, "daily": {}, "views": {}, "channels": {}, "planned": []})


if __name__ == "__main__":
    unittest.main()
