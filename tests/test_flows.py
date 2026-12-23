"""Offline test: fakes every HTTP call and checks the request sequence of each publisher.
Run: python3 -m unittest discover -s tests   (from tools/autopilot)"""
import json
import unittest
from unittest import mock

from _env import TMP

from autopilot import cli, store


class R:
    def __init__(self, data=None, status=200, headers=None):
        self._d, self.status_code, self.headers, self.text = data or {}, status, headers or {}, json.dumps(data)
    def json(self): return self._d
    def raise_for_status(self): pass


calls = []
FEED = {}  # GET feeds for the duplicate guard: {'media': [...], 'video_reels': [...]}

def fake(method):
    def f(url, *a, **kw):
        calls.append((method, url, kw.get("data") if not hasattr(kw.get("data"), "read") else "<file>",
                      kw.get("json"), kw.get("headers")))
        if "oauth/access_token" in url: return R({"access_token": "LONG"})
        if url.endswith("/me/accounts"): return R({"data": [{"id": "P1", "name": "Istorija bez filtera", "access_token": "PT",
                                                              "instagram_business_account": {"id": "IG1", "username": "istorijabezfiltera"}}]})
        if method == "GET" and url.endswith(("/IG1/media", "/video_reels")): return R({"data": FEED.get(url.rsplit("/", 1)[1], [])})
        if url.endswith("/IG1/media"): return R({"id": "C1", "uri": "https://rupload.facebook.com/ig-api-upload/v27.0/C1"})
        if "rupload" in url: return R({"success": True})
        if url.endswith("/C1"): return R({"status_code": "FINISHED"})
        if url.endswith("/media_publish"): return R({"id": "M1"})
        if url.endswith("/M1"): return R({"permalink": "https://instagram.com/reel/abc"})
        if url.endswith("/video_reels"):
            return R({"video_id": "V1", "upload_url": "https://rupload.facebook.com/video-upload/v27.0/V1"}) if kw["data"]["upload_phase"] == "start" else R({"success": True})
        if "oauth2.googleapis.com" in url: return R({"access_token": "GA"})
        if "upload/youtube" in url: return R({}, headers={"Location": "https://up.example/yt"})
        if url == "https://up.example/yt": return R({"id": "Y1"})
        if "open.tiktokapis.com/v2/oauth" in url: return R({"access_token": "TA", "refresh_token": "TR2"})
        if "inbox/video/init" in url: return R({"data": {"publish_id": "T1", "upload_url": "https://up.example/tt"}, "error": {"code": "ok"}})
        if url == "https://up.example/tt": return R({}, status=201)
        raise AssertionError("unexpected " + method + " " + url)
    return f


class Flows(unittest.TestCase):
    def setUp(self):
        (TMP / "tracker").mkdir(exist_ok=True); (TMP / "ready").mkdir(exist_ok=True)
        (TMP / "ready" / "v.mp4").write_bytes(b"0" * 1000)
        store.save_json(TMP / "data" / "videos" / "v1.json", {"id": "v1", "profile": "istorija", "title": "T",
            "file": "ready/v.mp4", "caption": "Naslov\nopis #istorija", "scheduled": "2030-01-01 19:00 CET"})
        store.save_json(TMP / "tokens.json", {"apps": {}, "accounts": {
            "youtube:istorija": {"refresh_token": "GR"}, "tiktok:istorija": {"refresh_token": "TR"}}})
        calls.clear()
        (TMP / "data" / "state" / "posted_ledger.json").unlink(missing_ok=True)

    def run_post(self, **kw):
        with mock.patch("requests.get", fake("GET")), mock.patch("requests.post", fake("POST")), \
             mock.patch("requests.put", fake("PUT")), mock.patch("time.sleep"):
            from autopilot.publishers import meta
            meta.auth("SHORT")
            return cli.post("v1", **kw)

    def test_post_now_all_platforms(self):
        out = self.run_post()["results"]
        self.assertEqual(out["instagram"]["status"], "published")
        self.assertEqual(out["instagram"]["url"], "https://instagram.com/reel/abc")
        self.assertEqual(out["facebook"]["status"], "published")
        self.assertEqual(out["youtube"]["status"], "private-needs-tap")
        self.assertEqual(out["tiktok"]["status"], "in-inbox-needs-tap")
        ig = [c for c in calls if c[0] == "POST" and c[1].endswith("/IG1/media")][0][2]
        self.assertEqual((ig["media_type"], ig["is_ai_generated"]), ("REELS", "true"))
        fin = [c for c in calls if c[0] == "POST" and c[1].endswith("/video_reels") and c[2]["upload_phase"] == "finish"][0][2]
        self.assertEqual((fin["video_state"], fin["is_ai_generated"]), ("PUBLISHED", "true"))
        # tracker got results; TikTok rotated refresh token saved
        v = store.find_video("v1")
        self.assertEqual(set(v["publish"]), {"instagram", "facebook", "youtube", "tiktok"})
        self.assertEqual(store.account("tiktok:istorija")["refresh_token"], "TR2")

    def run_ig_flaky(self, failures):
        """Instagram rupload answers ProcessingFailedError `failures` times, then works."""
        left = [failures]
        def post(url, *a, **kw):
            if "rupload.facebook.com/ig-api-upload" in url and left[0] > 0:
                left[0] -= 1
                calls.append(("POST", url, "<file>", None, None))
                return R({"debug_info": {"retriable": False, "type": "ProcessingFailedError",
                                         "message": "Request processing failed"}}, status=400)
            return fake("POST")(url, *a, **kw)
        with mock.patch("requests.get", fake("GET")), mock.patch("requests.post", post), \
             mock.patch("requests.put", fake("PUT")), mock.patch("time.sleep") as slept:
            from autopilot.publishers import meta
            meta.auth("SHORT")
            out = meta.post_instagram("istorija", str(TMP / "ready" / "v.mp4"), "Naslov\nopis #istorija")
        return out, slept, sum(1 for c in calls if "ig-api-upload" in c[1])

    def test_instagram_retries_up_to_8_uploads(self):
        """2026-12-13: three post runs failed after 5 uploads; the next run published the same reels."""
        from autopilot.publishers import meta
        out, _, uploads = self.run_ig_flaky(meta.IG_UPLOAD_TRIES - 1)
        self.assertEqual(out["status"], "published")
        self.assertEqual(uploads, meta.IG_UPLOAD_TRIES)

    def test_instagram_gives_up_after_last_try_without_waiting(self):
        from autopilot.publishers import meta
        with self.assertRaises(RuntimeError) as e:
            self.run_ig_flaky(99)
        self.assertIn(f"after {meta.IG_UPLOAD_TRIES} attempts", str(e.exception))
        self.assertEqual(sum(1 for c in calls if "ig-api-upload" in c[1]), meta.IG_UPLOAD_TRIES)

    def run_story_flaky(self, failures):
        """IG story upload answers ProcessingFailedError `failures` times; returns (result, uploaded file names)."""
        sent = []
        def rupload(url, token, path):
            sent.append(path)
            if len(sent) <= failures:
                raise RuntimeError("Meta API error 400: ProcessingFailedError")
        def get(url, *a, **kw):
            if url.endswith("/M1"):
                return R({"is_ai_generated": True, "permalink": "https://instagram.com/stories/abc"})
            return fake("GET")(url, *a, **kw)
        from autopilot.publishers import meta
        with mock.patch("requests.get", get), mock.patch("requests.post", fake("POST")), mock.patch("time.sleep"), \
             mock.patch.object(meta, "_rupload", rupload), mock.patch.object(meta, "ig_small_copy", lambda p: f"small-{p}"):
            meta.auth("SHORT")
            try:
                return meta.post_instagram_story("istorija", "story.mp4"), sent
            except RuntimeError as e:
                return str(e), sent

    def test_ig_story_falls_back_to_small_copy(self):
        """2026-12-23: 18-59 MB story copies failed 4 times and the run went red."""
        out, sent = self.run_story_flaky(2)
        self.assertEqual(out["status"], "published")
        self.assertEqual(sent, ["story.mp4", "story.mp4", "small-story.mp4"])
        out, sent = self.run_story_flaky(0)
        self.assertEqual(sent, ["story.mp4"])   # full quality when it works
        out, sent = self.run_story_flaky(99)
        self.assertIn("after 6 attempts", out); self.assertEqual(len(sent), 6)

    def test_duplicate_skip_settles_the_video(self):
        """2026-12-23: pfb-traktor-do-5000 was skipped as a duplicate on every run for two days."""
        from autopilot import alerts, due
        self.run_post(); calls.clear()
        slot = (store.now_local() - cli.timedelta(hours=2)).strftime("%Y-%m-%d %H:%M CET")
        store.save_json(TMP / "data" / "videos" / "v1-copy.json", {
            "id": "v1-copy", "profile": "istorija", "title": "Copy", "file": "ready/v.mp4", "caption": "Drugi opis",
            "scheduled": slot, "status": "scheduled", "autopilot": True, "runner": "actions",
            "autopilot_platforms": ["facebook"]})
        self.addCleanup((TMP / "data" / "videos" / "v1-copy.json").unlink)
        with mock.patch.dict("os.environ", {"AUTOPILOT_RUNNER": "actions"}), \
             mock.patch("requests.get", fake("GET")), mock.patch("requests.post", fake("POST")):
            self.assertEqual([d["video"] for d in cli.due()], ["v1-copy"])
            entry = cli._post_item(cli.due()[0])
            self.assertEqual(entry["results"]["facebook"], "skipped-duplicate")
            self.assertEqual(cli.due(), [])
        v = store.find_video("v1-copy")
        self.assertEqual(v["status"], "dropped")   # it never went out under this id
        self.assertNotIn("url", v["publish"]["facebook"])
        self.assertEqual(alerts.overdue_rows(), []); self.assertEqual(due.slots(), [])

    def test_second_run_skips(self):
        self.run_post(); calls.clear()
        out = self.run_post()["results"]
        self.assertTrue(all(r["status"] == "skipped" for r in out.values()))

    def test_duplicate_guard_skips_upload(self):
        # 2026-12-07: a "failed" post can still go live; a matching recent post is reused, not reposted
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+0000")
        FEED["media"] = [{"id": "OLD", "caption": "Naslov\nopis #istorija", "timestamp": now, "permalink": "https://instagram.com/reel/old"}]
        FEED["video_reels"] = [{"id": "FBOLD", "description": "Naslov\nopis #istorija", "created_time": now, "permalink_url": "/reel/FBOLD/"}]
        try:
            out = self.run_post()["results"]
        finally:
            FEED.clear()
        self.assertEqual(out["instagram"]["url"], "https://instagram.com/reel/old")
        self.assertEqual(out["facebook"]["url"], "https://www.facebook.com/reel/FBOLD/")
        self.assertFalse([c for c in calls if c[0] == "POST" and "rupload" in c[1]])

    def test_same_file_other_id_is_skipped(self):
        # 2026-12-08 (Milos): the same video must never go out twice on the same account
        self.run_post(); calls.clear()
        data = store.tracker()
        data["videos"].append({"id": "v1-copy", "profile": "istorija", "title": "Other title",
                               "file": "ready/v.mp4", "caption": "Drugi opis"})
        store.save_tracker(data)
        with mock.patch("requests.get", fake("GET")), mock.patch("requests.post", fake("POST")), \
             mock.patch("requests.put", fake("PUT")), mock.patch("time.sleep"):
            out = cli.post("v1-copy")["results"]
        self.assertTrue(all(r["status"] == "skipped-duplicate" for r in out.values()), out)
        self.assertEqual(out["instagram"]["url"], "https://instagram.com/reel/abc")
        self.assertFalse([c for c in calls if c[0] in ("POST", "PUT")])

    def test_different_file_posts(self):
        self.run_post(); calls.clear()
        (TMP / "ready" / "w.mp4").write_bytes(b"1" * 1000)
        data = store.tracker()
        data["videos"].append({"id": "w1", "profile": "istorija", "title": "W",
                               "file": "ready/w.mp4", "caption": "Drugi video"})
        store.save_tracker(data)
        with mock.patch("requests.get", fake("GET")), mock.patch("requests.post", fake("POST")), \
             mock.patch("requests.put", fake("PUT")), mock.patch("time.sleep"):
            out = cli.post("w1")["results"]
        self.assertEqual(out["instagram"]["status"], "published")
        self.assertEqual(out["facebook"]["status"], "published")

    def test_ledger_seeds_from_tracker(self):
        data = store.tracker()
        data["videos"][0]["publish"] = {"facebook": {"status": "published", "url": "https://fb/old"}}
        data["videos"].append({"id": "v9", "profile": "istorija", "title": "Same file",
                               "file": "ready/v.mp4", "caption": "x"})
        store.save_tracker(data)
        with mock.patch("requests.get", fake("GET")), mock.patch("requests.post", fake("POST")), \
             mock.patch("requests.put", fake("PUT")), mock.patch("time.sleep"):
            from autopilot.publishers import meta
            meta.auth("SHORT")
            out = cli.post("v9", only=["facebook"])["results"]
        self.assertEqual(out["facebook"]["status"], "skipped-duplicate")
        self.assertEqual(out["facebook"]["url"], "https://fb/old")

    def test_schedule_future(self):
        out = self.run_post(schedule=True)["results"]
        self.assertEqual(out["instagram"]["status"], "waiting")
        # FB is never scheduled natively (scheduled reels got no reach, 2026-12-13): it waits for the slot
        self.assertEqual(out["facebook"]["status"], "waiting")
        self.assertFalse([c for c in calls if c[0] == "POST" and c[1].endswith("/video_reels")])


    def test_plan_and_run(self):
        data = store.tracker()
        data["videos"].append({"id": "v2", "profile": "istorija", "title": "T2", "status": "ready",
                               "file": "ready/v.mp4", "caption": "c"})
        data["videos"][0]["scheduled"] = "2000-01-01 19:00 CET"
        store.save_tracker(data)
        planned = cli.plan(apply=True)
        self.assertEqual([p["video"] for p in planned], ["v2"])
        self.assertTrue(store.find_video("v2")["autopilot"])
        self.assertEqual(cli.due(), [])  # v1 not opted in, v2 in the future
        cli.set_queue("v1")
        data = store.tracker(); data["videos"][0]["scheduled"] = store.now_local().strftime("%Y-%m-%d %H:%M CET")
        store.save_tracker(data)
        with mock.patch("requests.get", fake("GET")), mock.patch("requests.post", fake("POST")), \
             mock.patch("requests.put", fake("PUT")), mock.patch("time.sleep"):
            from autopilot.publishers import meta
            meta.auth("SHORT")
            ran = cli.run()
        self.assertEqual(ran[0]["video"], "v1")
        self.assertEqual(store.find_video("v1")["status"], "posted")
        self.assertEqual(cli.due(), [])


if __name__ == "__main__":
    unittest.main()
