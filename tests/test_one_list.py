"""2026-12-16 (Milos: "planned videos are a mess", "videos posted long ago on the TikTok schedule",
"remove multiple sources of truth"): the Planned tab and the TikTok-to-post list are built from
data/videos only, and a TikTok leaves the list once it is among the account's live posts."""
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

import _env  # noqa: F401

from autopilot import cli, due, publish_stats as ps, store


class OneList(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for name, val in (("ROOT", self.tmp / "project"), ("DATA", self.tmp / "data"),
                          ("VIDEOS_DIR", self.tmp / "data" / "videos"),
                          ("TRACKER", self.tmp / "project" / "tracker" / "tracker.json"),
                          ("TRACKER_EXTRA", self.tmp / "data" / "tracker_extra.json")):
            p = mock.patch.object(store, name, val); p.start(); self.addCleanup(p.stop)
        self.now = store.now_local().replace(second=0, microsecond=0)

    def video(self, vid, hours=None, profile="istorija", **extra):
        v = {"id": vid, "profile": profile, "title": vid.upper(), "status": "scheduled", "autopilot": True,
             "runner": "actions", "caption": f"Opis za {vid}, dovoljno dug da se prepozna. #a #b #c #d #e #f #g", **extra}
        if hours is not None:
            v["scheduled"] = (self.now + timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M CET")
        store.save_json(store.video_file(vid), v)
        return v

    def live(self, caption, hours=0, rid="t1"):
        return {"id": rid, "caption": caption, "at": (self.now + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%S%z")}

    def test_tiktok_mode(self):
        ist, polj = store.channels()["istorija"], store.channels()["poljoprivreda"]
        self.assertEqual(cli.tiktok_mode({}, ist), "inbox")
        self.assertEqual(cli.tiktok_mode({"autopilot_platforms": ["facebook"]}, ist), "no")       # FB-only repost
        self.assertEqual(cli.tiktok_mode({"autopilot_platforms": ["instagram"], "tiktok": "inbox"}, ist), "inbox")
        self.assertEqual(cli.tiktok_mode({"tiktok_inbox": False}, ist), "hand")
        self.assertEqual(cli.tiktok_mode({}, polj), "no")                                         # channel has no TikTok
        self.assertEqual(cli.tiktok_mode({"tiktok": "hand"}, polj), "hand")
        self.assertEqual(cli.tiktok_mode({"tiktok": "bogus"}, polj), "no")

    def test_explicit_inbox_survives_a_platform_list_without_tiktok(self):
        """Kampala Hearts 2026-12-16: Facebook moved to a catch-up entry, autopilot_platforms became
        [instagram, youtube], and the early TikTok inbox upload silently stopped."""
        self.video("ep", 1, profile="lovelies", autopilot_platforms=["instagram", "youtube"], tiktok="inbox")
        self.video("fb", 1, profile="lovelies", autopilot_platforms=["facebook"])
        got = {s["id"]: s["tiktok"] for s in due.slots(self.now)}
        self.assertEqual(got, {"ep": True, "fb": False})

    def test_planned_is_only_what_is_still_to_come(self):
        self.video("soon", 5)
        self.video("gone", -5, publish={p: {"status": "published"} for p in ("instagram", "facebook", "youtube")})
        self.video("late", -5, publish={"instagram": {"status": "error"}})
        self.video("ancient", -24 * 5)
        self.video("posted", -30, status="posted")
        self.video("dropped", 9, status="dropped")
        self.video("made", status="ready", scheduled="2026-12-03 13:00 CET")   # stale old date: no date shown
        self.video("stefa", 3, profile="none")
        rows = {r["id"]: r for r in ps.build_planned(self.now)}
        self.assertEqual(sorted(rows), ["late", "made", "soon"])
        self.assertEqual([rows[k]["status"] for k in ("late", "made", "soon")], ["Overdue", "Made", "Scheduled"])
        self.assertEqual(rows["made"]["when"], "")
        self.assertIn("tiktok", rows["soon"]["platforms"])

    def test_tiktok_list_drops_what_is_live(self):
        a = self.video("a", -20)                                   # posted yesterday with the same caption
        self.video("b", -2, publish={"tiktok": {"status": "in-inbox-needs-tap"}})
        self.video("c", 30, sound="Trik FX – Robija")
        self.video("old", -24 * 4)                                 # never posted, 4 days old: not chased
        self.video("fbonly", 3, autopilot_platforms=["facebook"])
        self.video("hold", 3, status="hold")
        self.video("hand", 50, profile="poljoprivreda", tiktok="hand", tiktok_account="kombend",
                   caption="IMT vs Rakovica · Epizoda 1\nIMT 539 ili Rakovica 65? Vezali smo ih lancem da vidimo ko je jači ⛓️")
        out = {"channels": {"istorija": {"tiktok": [self.live(a["caption"], -19)]},
                            "kombend": {"tiktok": [self.live("IMT ili Rakovica? Vezali smo ih lancem da vidimo ko je jači ⛓️ Za koga navijaš?", -3, "k1")]}}}
        rows = ps.build_tiktok(out, self.now)
        self.assertEqual([r["id"] for r in rows], ["b", "c"])
        b, c = rows
        self.assertTrue(b["inbox"]); self.assertFalse(c["inbox"])
        self.assertEqual(c["caption"].count("#"), 5); self.assertEqual(c["tags_cut"], 2)
        self.assertEqual((c["sound"], c["sound_hint"]), ("Trik FX – Robija", ""))
        self.assertTrue(b["sound_hint"])
        planned = {r["id"]: r for r in ps.build_planned(self.now, out)}
        self.assertEqual(planned["hand"]["ps"]["tiktok"], "done")

    def test_series_episode_is_not_taken_for_an_old_one(self):
        cap = "Kampala Hearts • S2 Part {n}: {t} 💔 Kampala's worst mother-in-law is back. Follow for the next part!"
        e7 = self.video("e7", 2, profile="lovelies", caption=cap.format(n=7, t="Mama Did It Again"))
        self.video("e6", -22, profile="lovelies", caption=cap.format(n=6, t="Kato Investigates"))
        rows = {"lovelies": [self.live(cap.format(n=6, t="Kato Investigates"), -21, "p6"),
                             self.live(cap.format(n=1, t="Next Door").replace("S2 Part 1", "Part 1 of 10"), -24 * 20, "old")]}
        got = ps.tiktok_matches([(v, "lovelies", store.parse_slot(v["scheduled"])) for v in
                                 (e7, store.find_video("e6"))], rows)
        self.assertEqual({k: r["id"] for k, r in got.items()}, {"e6": "p6"})

    def test_rewritten_first_line_still_matches_near_the_slot(self):
        v = self.video("rev", -20, caption="Prva vazdušna borba u ratu – revolverom, avgusta 1914. Srpski pilot Miodrag Tomić i austrougarski izviđač pucali su jedan na drugog iznad Cera.")
        r = self.live("Prva vazdušna borba u Prvom svetskom ratu vodila se revolverom. Srpski pilot Miodrag Tomić i austrougarski izviđač iznad Cera 1914.", -21)
        self.assertGreaterEqual(ps._tiktok_score(v, r, store.parse_slot(v["scheduled"])), 1)
        self.assertEqual(ps._tiktok_score(v, self.live("Nešto sasvim drugo o kralju Milanu i kraljici Nataliji.", -21),
                                          store.parse_slot(v["scheduled"])), 0)

    def inbox(self, vid, hours, caption=None, **extra):
        at = (self.now + timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M")
        return self.video(vid, hours + 1, status="posted", publish={"tiktok": {"status": "in-inbox-needs-tap", "at": at}},
                          **({"caption": caption} if caption else {}), **extra)

    def test_inbox_videos_wait_longer_than_three_days(self):
        """2026-12-29: the S2 finale, sent to the inbox 10 days before and never published, was not on the list."""
        media = {"status": "ready", "files": {"a.mp4": {"asset_id": 7, "name": "a.mp4", "size": 2e6, "role": "video"},
                                              "a-tiktok.mp4": {"asset_id": 8, "name": "a-tiktok.mp4", "size": 1e6, "role": "tiktok"}}}
        self.inbox("finale", -24 * 10, media=media)
        self.inbox("ages", -24 * 40)
        self.video("unsent", -24 * 10, status="posted")
        out = {"channels": {"istorija": {"tiktok": [self.live("Nešto sasvim drugo o kralju Milanu.", -24 * 60)]}}}
        rows = ps.build_tiktok(out, self.now)
        self.assertEqual([r["id"] for r in rows], ["finale"])
        self.assertTrue(rows[0]["inbox"]); self.assertEqual(rows[0]["dl"]["asset"], 8); self.assertNotIn("maybe", rows[0])
        # the pulled posts do not reach back to it, or there are none: it can't be checked, so it is not claimed
        out["channels"]["istorija"]["tiktok"][0]["at"] = self.live("", -24 * 5)["at"]
        self.assertEqual(ps.build_tiktok(out, self.now), [])
        self.assertEqual(ps.build_tiktok({"channels": {}}, self.now), [])

    def test_post_with_the_wrong_caption_is_flagged_not_hidden(self):
        """S2 Part 8 went out with Part 9's caption, and Part 9 later with its own."""
        cap = "Kampala Hearts S2 Part {}. {}"
        self.inbox("p8", -24 * 6, cap.format(8, "Her dresses, his label: Brian stole the whole collection."), profile="lovelies")
        p9 = self.inbox("p9", -24 * 5, cap.format(9, "Fashion Week, and the doctor finds two heartbeats."), profile="lovelies")
        self.inbox("p10", -24 * 4 - 12, cap.format(10, "Kato marries Grace at last, and the water breaks."), profile="lovelies")
        posts = [self.live(p9["caption"], -24 * 6 + 1, "first"), self.live(p9["caption"], -24 * 4, "second"),
                 self.live("Something old and unrelated to all of this.", -24 * 20, "old")]
        rows = {r["id"]: r for r in ps.build_tiktok({"channels": {"lovelies": {"tiktok": posts}}}, self.now)}
        self.assertEqual(sorted(rows), ["p10", "p8"])
        self.assertEqual(rows["p8"]["maybe"]["at"], posts[0]["at"])
        self.assertNotIn("maybe", rows["p10"])      # one spare post explains one video only


if __name__ == "__main__":
    unittest.main()
