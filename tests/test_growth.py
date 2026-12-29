"""Offline tests for the 2026-12-15 growth-plan features: due.json + smart ticks, watch time,
first comment, weekly picks, media kit."""
import json
import shutil
import subprocess
import tempfile
import unittest
from collections import Counter
from datetime import timedelta
from pathlib import Path
from unittest import mock

import _env  # noqa: F401  (test env before autopilot)

import requests

from autopilot import due, kit, picks, stats, store
from autopilot.publishers import meta

ROOT = Path(__file__).resolve().parent.parent
FN = ROOT / "netlify" / "functions"


class Due(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for name, val in (("ROOT", self.tmp / "project"), ("DATA", self.tmp / "data"),
                          ("VIDEOS_DIR", self.tmp / "data" / "videos"),
                          ("TRACKER", self.tmp / "project" / "tracker" / "tracker.json"),
                          ("TRACKER_EXTRA", self.tmp / "data" / "tracker_extra.json")):
            p = mock.patch.object(store, name, val); p.start(); self.addCleanup(p.stop)

    def video(self, vid, slot, **extra):
        v = {"id": vid, "profile": "istorija", "status": "scheduled", "autopilot": True, "runner": "actions",
             "scheduled": slot.strftime("%Y-%m-%d %H:%M CET"), **extra}
        store.save_json(store.video_file(vid), v)

    def test_slots(self):
        now = store.now_local().replace(second=0, microsecond=0)
        self.video("soon", now + timedelta(hours=2))
        self.video("ig-done", now - timedelta(minutes=5), autopilot_platforms=["instagram"],
                   publish={"instagram": {"status": "published"}, "tiktok": {"status": "in-inbox-needs-tap"}})
        self.video("tt-left", now - timedelta(minutes=5), autopilot_platforms=["instagram", "tiktok"],
                   publish={"instagram": {"status": "published"}})
        self.video("held", now + timedelta(hours=1), status="hold")
        self.video("other", now + timedelta(hours=1), runner=None)
        self.video("far", now + timedelta(days=30))
        self.video("fb-only", now + timedelta(hours=3), autopilot_platforms=["facebook"])
        rows = due.slots(now)
        self.assertEqual([(r["id"], r["post"], r["tiktok"]) for r in rows], [("tt-left", False, True), ("soon", True, True), ("fb-only", True, False)])
        self.assertTrue(rows[0]["at"].endswith("Z"))


@unittest.skipUnless(shutil.which("node"), "node not installed")
class Ticks(unittest.TestCase):
    def decide(self, fn, *cases):
        js = (f"const d=require({json.dumps(str(FN / fn))}).decide;const C={json.dumps(cases)};"
              "console.log(JSON.stringify(C.map(c=>d(c[0],new Date(c[1]),c[2],c[3]))))")
        return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)

    def test_files_share_code(self):
        a, b = ((FN / f).read_text().splitlines()[2:] for f in ("post-run.js", "post-early.js"))
        self.assertEqual(a, b)

    def test_decide(self):
        due_ = {"generated": "2026-12-16T16:07:00Z", "slots": [
            {"id": "a", "at": "2026-12-16T17:00:00Z", "post": True, "tiktok": False},
            {"id": "b", "at": "2026-12-16T19:00:00Z", "post": True, "tiktok": True}]}
        out = self.decide("post-run.js",
                          ["post", "2026-12-16T17:01:00Z", due_, None],      # slot a just started
                          ["post", "2026-12-16T17:31:00Z", due_, None],      # 31 min late, not the hourly retry
                          ["post", "2026-12-16T18:01:00Z", due_, None],      # hourly retry for a
                          ["post", "2026-12-16T16:31:00Z", due_, None],      # nothing due
                          ["early", "2026-12-16T17:38:00Z", due_, None],     # b needs TikTok in 82 min
                          ["post", "2026-12-16T16:31:00Z", None, None],      # no due.json, 17:31 Belgrade: no slot
                          ["post", "2026-12-16T17:01:00Z", None, None],      # no due.json, 18:01 Belgrade (winter)
                          ["post", "2026-07-01T16:01:00Z", None, None],      # 18:01 Belgrade in summer (DST)
                          ["post", "2026-12-16T16:31:00Z", due_, 1765903000000])  # main changed after due.json
        self.assertEqual(out, ["slot a", "", "retry a", "", "early b", "", "fallback 18:00", "fallback 18:00", ""])


class TiktokWanted(unittest.TestCase):
    def test_respects_autopilot_platforms(self):
        from autopilot import cli
        ch = {"platforms": ["facebook", "tiktok"]}
        with mock.patch.object(store, "account", lambda k: {"x": 1}):
            self.assertFalse(cli.tiktok_wanted({"autopilot_platforms": ["facebook"]}, ch, "lovelies"))
            self.assertTrue(cli.tiktok_wanted({"autopilot_platforms": ["facebook", "tiktok"]}, ch, "lovelies"))
            self.assertTrue(cli.tiktok_wanted({}, ch, "lovelies"))


class Watch(unittest.TestCase):
    def test_fb_watch(self):
        ins = {"data": [{"name": "post_video_avg_time_watched", "values": [{"value": 12500}]},
                        {"name": "post_video_retention_graph", "values": [{"value": {str(i): 1 - i / 40 for i in range(41)}}]}]}
        out = stats.fb_watch(ins, 40)
        self.assertEqual(out["avg_watch_s"], 12.5)
        self.assertEqual(out["watched_pct"], 31.2)
        self.assertEqual(out["hold_3s"], 92)
        self.assertEqual(stats.fb_watch({"data": []}, 40), {})

    def test_yt_watch_reads_rows_with_a_supported_sort(self):
        r = mock.Mock(status_code=200, json=lambda: {"rows": [["v1", 900, 12.34, 61.25]]})
        with mock.patch.object(stats.requests, "get", return_value=r) as g:
            self.assertEqual(stats.yt_watch("tok"), {"v1": {"avg_watch_s": 12.3, "watched_pct": 61.2}})
        self.assertEqual(g.call_args.kwargs["params"]["sort"], "-views")   # sorting by watch time is refused

    def test_yt_watch_error_is_raised(self):
        class R:
            status_code = 403
            text = "x"
            def json(self): return {"error": {"message": "YouTube Analytics API has not been used"}}
        with mock.patch.object(requests, "get", lambda *a, **k: R()):
            with self.assertRaisesRegex(RuntimeError, "403"):
                stats.yt_watch("tok")


class FirstComment(unittest.TestCase):
    def test_text(self):
        ch = {"first_comment": {"traktor|imt": ["T?"], "*": ["D?"]}}
        self.assertEqual(meta.first_comment_text({"id": "a", "title": "IMT 539 u 3D"}, ch), "T?")
        self.assertEqual(meta.first_comment_text({"id": "a", "caption": "malina"}, ch), "D?")
        self.assertIsNone(meta.first_comment_text({"id": "a", "first_comment": False}, ch))
        self.assertEqual(meta.first_comment_text({"id": "a", "first_comment": "Own?"}, ch), "Own?")
        self.assertIsNone(meta.first_comment_text({"id": "a"}, {}))
        pool = {"first_comment": ["1", "2", "3"]}
        self.assertEqual(meta.first_comment_text({"id": "x"}, pool), meta.first_comment_text({"id": "x"}, pool))

    def test_whole_words_and_caption_question(self):
        ch = {"first_comment": {"traktor|tomo": ["T?"], "*": ["D?"]}}
        # "tomo" inside "automobil" must not pick the tractor question (Yugo, 2026-12-27)
        self.assertEqual(meta.first_comment_text({"id": "a", "caption": "najgori automobil"}, ch), "D?")
        cap = "Hook pitanje?\nTekst.\nKoliko bi ti dao za jednog Jugu? 👇\nIzvori: Wiki?\n#yugo #a?"
        self.assertEqual(meta.caption_question(cap), "Koliko bi ti dao za jednog Jugu? 👇")
        self.assertEqual(meta.caption_question("Niva ili Doblo?"), "Niva ili Doblo? 👇")
        self.assertIsNone(meta.caption_question("bez pitanja\n#tag?"))
        ch2 = dict(ch, first_comment_from_caption=True)
        self.assertEqual(meta.first_comment_text({"id": "a", "caption": cap}, ch2), "Koliko bi ti dao za jednog Jugu? 👇")
        self.assertEqual(meta.first_comment_text({"id": "a", "caption": cap, "first_comment": "Own?"}, ch2), "Own?")
        self.assertEqual(meta.first_comment_text({"id": "a", "caption": "tomo bez pitanja"}, ch2), "T?")

    def test_skips_when_already_commented_and_never_raises(self):
        acct = {"page_id": "P", "page_token": "t", "ig_username": "me"}

        class R:
            status_code = 200
            def __init__(self, d): self.d = d
            def json(self): return self.d
        posted = []
        with mock.patch.object(meta, "_acct", lambda *a: acct), \
             mock.patch.object(requests, "get", lambda *a, **k: R({"data": [{"from": {"id": "P"}}]})), \
             mock.patch.object(requests, "post", lambda *a, **k: posted.append(a) or R({"id": "c"})):
            self.assertEqual(meta.first_comment("c", "facebook", "v1", "Q?")["status"], "skipped")
        self.assertEqual(posted, [])
        with mock.patch.object(meta, "_acct", lambda *a: acct), \
             mock.patch.object(requests, "get", lambda *a, **k: R({"data": []})), \
             mock.patch.object(requests, "post", lambda *a, **k: R({"id": "c9"})):
            self.assertEqual(meta.first_comment("c", "instagram", "m1", "Q?"), {"status": "posted", "id": "c9", "text": "Q?"})
        with mock.patch.object(meta, "_acct", side_effect=SystemExit("no login")):
            self.assertEqual(meta.first_comment("c", "facebook", "v1", "Q?")["status"], "error")


class Picks(unittest.TestCase):
    def test_classify_and_picks(self):
        rows = [{"page": "poljoprivreda", "platform": "facebook", "id": "1", "post": "p", "text": "Koliko je cena za IMT 539?"},
                {"page": "poljoprivreda", "platform": "instagram", "id": "2", "post": "p", "text": "Može li imt 577 sledeće?"},
                {"page": "poljoprivreda", "platform": "facebook", "id": "3", "post": "p", "text": "https://youtu.be/x?y"},
                {"page": "poljoprivreda", "platform": "facebook", "id": "4", "post": "p", "text": "Rakovica je bolja", "ours": True},
                {"page": "istorija", "platform": "facebook", "id": "5", "post": "p", "text": "Prodajem Tomo Vinkovića 420"}]
        c = picks.classify(rows)
        self.assertEqual([r["id"] for r in c["buy"]], ["1", "5"])
        self.assertEqual([r["id"] for r in c["ask"]], ["2"])
        self.assertEqual(c["machines"], Counter({"imt 539": 1, "imt 577": 1, "tomo vinković": 1}))
        chosen = picks.picks(c, [{"title": "T", "url": "u", "views_per_day": 5}])
        self.assertEqual(len(chosen), 3)
        self.assertIn("Answer a viewer question", [p["pick"] for p in chosen])
        self.assertIn("Weekly picks", picks.text(c, [], chosen, picks._since()))


class Kit(unittest.TestCase):
    def test_render(self):
        out = {"at": "2026-12-15T23:00", "followers": {"poljoprivreda": {"facebook": 1632}, "kombend": {"tiktok": 1188}},
               "channels": {"poljoprivreda": {"facebook": [{"title": "IMT vs Rakovica", "views": 409000, "likes": 9000, "comments": 1000, "url": "u"}]},
                            "kombend": {"tiktok": [{"caption": "IMT 539 <3D>", "views": 190000, "likes": 0, "comments": 0}]}}}
        conf = {"channels": {"poljoprivreda": ["facebook"], "kombend": ["tiktok"]}, "brand": "B",
                "packages": [{"name": "P", "what": "W", "eur": 150}], "show_prices": False}
        page = kit.render(out, conf)
        self.assertIn("599 hilj.", page)
        self.assertIn("cena na upit", page)
        self.assertIn("&lt;3D&gt;", page)
        page = kit.render(out, dict(conf, show_prices=True, rsd_per_eur=117))
        self.assertIn("150 € <small>(17.550 RSD)</small>", page)
        self.assertIsNone(kit.render(out, {}))


if __name__ == "__main__":
    unittest.main()
