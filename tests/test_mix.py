"""2026-12-17 (Milos): proven formats get ~70% of the slots, weaker ones ~30% (kept, spread out);
two posts on one account at least min_gap_hours apart."""
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import _env  # noqa: F401

from autopilot import mix, store

CH = {"poljoprivreda": {"tracker_profiles": ["poljoprivreda"], "platforms": ["instagram", "facebook"],
                        "mix": {"proven_share": 0.7, "formats": {"masine-3d": "3d|traktor"}, "proven": ["masine-3d"],
                                "times": ["12:00", "16:00", "19:30"], "min_gap_hours": 3}},
      "istorija": {"tracker_profiles": ["istorija"], "platforms": ["facebook", "instagram"]}}


class Mix(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for name, val in (("DATA", self.tmp / "data"), ("VIDEOS_DIR", self.tmp / "data" / "videos"),
                          ("TRACKER_EXTRA", self.tmp / "data" / "tracker_extra.json")):
            p = mock.patch.object(store, name, val); p.start(); self.addCleanup(p.stop)
        p = mock.patch.object(store, "channels", lambda: CH); p.start(); self.addCleanup(p.stop)
        self.now = datetime(2026, 12, 17, 10, 0, tzinfo=store.TZ)

    def video(self, vid, slot, profile="poljoprivreda", **extra):
        v = {"id": vid, "profile": profile, "title": vid, "status": "scheduled", "autopilot": True,
             "runner": "actions", "scheduled": slot + " CET", **extra}
        store.save_json(store.video_file(vid), v)

    def slots(self):
        return {v["id"]: v["scheduled"][:16] for v in store.tracker()["videos"]}

    def test_rebalance_two_proven_one_other_a_day_and_keeps_fixed(self):
        for i in range(6):
            self.video(f"story-{i}", f"2026-12-18 {10 + i}:00")
        for i in range(4):
            self.video(f"traktor-{i}", f"2026-12-2{i} 19:30")
        self.video("yt-story", "2026-12-18 19:30", publish={"youtube": {"status": "scheduled"}})
        self.video("pinned-3d", "2026-12-18 13:00", pin=True)
        r = mix.rebalance("poljoprivreda", apply=True, now=self.now)
        s = self.slots()
        self.assertEqual(s["yt-story"], "2026-12-18 19:30")
        self.assertEqual(s["pinned-3d"], "2026-12-18 13:00")
        # Dec 18 has room for one more proven video (16:00 is 3 h from both fixed posts); then 3D first:
        # the earliest slots of the day go to 3D, the photo story gets the last one
        self.assertEqual(s["traktor-0"], "2026-12-18 16:00")
        self.assertEqual(s["traktor-1"], "2026-12-19 12:00")
        self.assertEqual(s["traktor-2"], "2026-12-19 16:00")
        self.assertEqual(s["traktor-3"], "2026-12-20 12:00")
        self.assertTrue(all(s[k].endswith("19:30") for k in s if k.startswith("story") and s[k] >= "2026-12-19"))
        per_day = {}
        for vid, slot in s.items():
            per_day.setdefault(slot[:10], []).append(vid)
        for day, ids in per_day.items():
            self.assertLessEqual(sum(1 for i in ids if "story" in i), 1, day)
        self.assertEqual(r["unplaced"], [])
        self.assertTrue(all(v.startswith("story") for v in [k for k, x in s.items() if x >= "2026-12-21"]))
        self.assertEqual(mix.gap_clashes("poljoprivreda", start=self.now), [])

    def test_3d_first_per_account_and_multi_platform_before_backfill(self):
        # Milos 2026-12-21: everywhere 3D first, at least 2 3D + 1 photo story a day
        self.video("polj-story", "2026-12-18 12:00")
        self.video("pfb-traktor-old", "2026-12-18 16:00", autopilot_platforms=["facebook"])
        self.video("polj-3d-a", "2026-12-19 18:00")
        self.video("polj-3d-b", "2026-12-20 15:00")
        mix.rebalance("poljoprivreda", apply=True, now=self.now)
        s = self.slots()
        self.assertEqual(s["polj-3d-a"], "2026-12-18 12:00")
        self.assertEqual(s["polj-3d-b"], "2026-12-18 16:00")
        self.assertEqual(s["polj-story"], "2026-12-18 19:30")
        self.assertEqual(s["pfb-traktor-old"], "2026-12-19 12:00")
        self.assertEqual(mix.gap_clashes("poljoprivreda", start=self.now), [])

    def test_gap_fix_moves_the_movable_post_earlier_same_day(self):
        self.video("ist-main", "2026-12-18 20:00", profile="istorija", publish={"youtube": {"status": "scheduled"}})
        self.video("ifb-extra", "2026-12-18 18:00", profile="istorija", autopilot_platforms=["facebook"])
        self.assertEqual(len(mix.gap_clashes("istorija", start=self.now)), 1)
        r = mix.fix_gaps("istorija", apply=True, now=self.now)
        self.assertEqual(r["moves"][0]["to"], "2026-12-18 17:00 CET")
        self.assertEqual(self.slots()["ist-main"], "2026-12-18 20:00")
        self.assertEqual(mix.gap_clashes("istorija", start=self.now), [])

    def test_different_platforms_do_not_clash(self):
        self.video("a", "2026-12-18 18:00", profile="istorija", autopilot_platforms=["facebook"])
        self.video("b", "2026-12-18 18:30", profile="istorija", autopilot_platforms=["instagram"])
        self.assertEqual(mix.gap_clashes("istorija", start=self.now), [])

    def test_alert_lines_flag_low_share(self):
        rep = {"poljoprivreda": {"gap_clashes": [], "share_7d": {"proven": 1, "other": 4, "share": 0.2, "target": 0.7}}}
        self.assertIn("20%", mix.alert_lines(rep)[0])


if __name__ == "__main__":
    unittest.main()
