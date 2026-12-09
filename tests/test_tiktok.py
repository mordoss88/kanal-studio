"""TikTok in Actions: cached access token, secret merge/save, login guard, stats rows."""
import json
import time
import unittest
from unittest import mock

from _env import TMP  # noqa: F401  (sets the temp project root first)

from autopilot import stats, store, tiktok_tokens
from autopilot.publishers import tiktok


class R:
    def __init__(self, data):
        self._d = data
    def json(self):
        return self._d


def reset(accounts=None):
    store.save_json(store.SECRETS, {"apps": {}, "accounts": accounts or {}})
    if tiktok_tokens.SNAP.exists():
        tiktok_tokens.SNAP.unlink()


class TokenCache(unittest.TestCase):
    def test_fresh_access_token_is_reused(self):
        reset({"tiktok:istorija": {"refresh_token": "R1", "access_token": "A1",
                                   "access_expires_at": int(time.time()) + 7200}})
        with mock.patch("requests.post") as post:
            self.assertEqual(tiktok._access_token("istorija"), "A1")
            post.assert_not_called()

    def test_refresh_stores_rotated_token_and_expiry(self):
        reset({"tiktok:istorija": {"refresh_token": "R1", "open_id": "O1"}})
        with mock.patch("requests.post", return_value=R({"access_token": "A2", "refresh_token": "R2",
                                                         "expires_in": 86400})):
            self.assertEqual(tiktok._access_token("istorija"), "A2")
        a = store.account("tiktok:istorija")
        self.assertEqual((a["refresh_token"], a["access_token"], a["open_id"]), ("R2", "A2", "O1"))
        self.assertGreater(a["access_expires_at"], time.time() + 80000)

    def test_stats_refresh_early(self):
        reset({"tiktok:istorija": {"refresh_token": "R1", "access_token": "A1",
                                   "access_expires_at": int(time.time()) + 3600}})
        with mock.patch("requests.post", return_value=R({"access_token": "A2", "refresh_token": "R2"})):
            self.assertEqual(tiktok._access_token("istorija", min_left=6 * 3600), "A2")


class Secret(unittest.TestCase):
    def test_merge_takes_only_the_tiktok_secret(self):
        reset({"meta:istorija": {"page_token": "P"}, "tiktok:istorija": {"refresh_token": "SHARED"}})
        got = tiktok_tokens.merge(json.dumps({"tiktok:lovelies": {"refresh_token": "L1"}}))
        acc = store.secrets()["accounts"]
        self.assertEqual(got, ["tiktok:lovelies"])
        self.assertNotIn("tiktok:istorija", acc)   # never refresh a login another runner uses
        self.assertIn("meta:istorija", acc)

    def test_save_only_when_changed(self):
        reset()
        tiktok_tokens.merge(json.dumps({"tiktok:istorija": {"refresh_token": "R1"}}))
        self.assertFalse(tiktok_tokens.save()["saved"])
        store.save_account("tiktok:istorija", {"refresh_token": "R2"})
        with mock.patch.dict("os.environ", {"GITHUB_REPOSITORY": "o/r"}), \
                mock.patch("subprocess.run") as run:
            run.return_value.returncode = 0
            self.assertTrue(tiktok_tokens.save()["saved"])
        args, kw = run.call_args
        self.assertEqual(args[0][:4], ["gh", "secret", "set", "TIKTOK_TOKENS"])
        self.assertEqual(json.loads(kw["input"])["tiktok:istorija"]["refresh_token"], "R2")
        self.assertFalse(tiktok_tokens.save()["saved"])

    def test_auth_refuses_other_account(self):
        reset({"tiktok:istorija": {"refresh_token": "R1", "open_id": "MINE"}})
        tok = {"access_token": "A", "refresh_token": "R9", "open_id": "STRANGER"}
        with mock.patch.object(store, "channels", return_value={"istorija": {"platforms": ["tiktok"]}}), \
                mock.patch("requests.post", return_value=R(tok)):
            with self.assertRaises(SystemExit):
                tiktok_tokens.auth("istorija", "CODE")
            self.assertEqual(store.account("tiktok:istorija")["refresh_token"], "R1")
            tiktok_tokens.auth("istorija", "CODE", force=True)
        self.assertEqual(store.account("tiktok:istorija")["open_id"], "STRANGER")


    def test_auth_refuses_account_of_another_channel_and_fixes_duplicates(self):
        chans = {"istorija": {"platforms": ["tiktok"]}, "lovelies": {"platforms": ["tiktok"]}}
        reset({"tiktok:lovelies": {"refresh_token": "L", "open_id": "LOVE"},
               "tiktok:istorija": {"refresh_token": "DUP", "open_id": "LOVE"}})   # the Dec 8 mix-up
        with mock.patch.object(store, "channels", return_value=chans):
            with mock.patch("requests.post", return_value=R({"access_token": "A", "refresh_token": "R",
                                                             "open_id": "LOVE"})):
                with self.assertRaises(SystemExit):
                    tiktok_tokens.auth("istorija", "CODE")
            with mock.patch("requests.post", return_value=R({"access_token": "A", "refresh_token": "IST",
                                                             "open_id": "ISTORIJA"})):
                tiktok_tokens.auth("istorija", "CODE")
        self.assertEqual(store.account("tiktok:istorija")["open_id"], "ISTORIJA")


    def test_forget_removes_one_channel_and_saves(self):
        reset()
        tiktok_tokens.merge(json.dumps({"tiktok:istorija": {"open_id": "I"}, "tiktok:kombend": {"open_id": "I"}}))
        self.assertTrue(tiktok_tokens.forget("kombend")["removed"])
        now, diff = tiktok_tokens.changed()
        self.assertEqual(sorted(now), ["tiktok:istorija"])
        self.assertTrue(diff)


class Stats(unittest.TestCase):
    def test_video_rows_and_paging(self):
        reset({"tiktok:istorija": {"refresh_token": "R1", "access_token": "A1",
                                   "access_expires_at": int(time.time()) + 86000}})
        pages = [R({"data": {"videos": [{"id": 7, "video_description": "Kuga", "create_time": 1765000000,
                                          "share_url": "https://tiktok.com/@x/video/7", "view_count": 120,
                                          "like_count": 9, "comment_count": 2, "share_count": 1}],
                             "has_more": True, "cursor": 111}, "error": {"code": "ok"}}),
                 R({"data": {"videos": [{"id": 6, "title": "Old", "create_time": 1764000000, "view_count": 5}],
                             "has_more": False}, "error": {"code": "ok"}})]
        with mock.patch("requests.post", side_effect=pages) as post:
            rows = stats._tt("istorija")
        self.assertEqual(post.call_args_list[1].kwargs["json"], {"max_count": 20, "cursor": 111})
        self.assertIn("view_count", post.call_args_list[0].kwargs["params"]["fields"])
        self.assertEqual(rows[0], {"id": "7", "caption": "Kuga", "at": "2025-12-06T05:46:40+0000",
                                   "url": "https://tiktok.com/@x/video/7", "views": 120, "likes": 9,
                                   "comments": 2, "shares": 1})
        self.assertEqual(rows[1]["caption"], "Old")

    def test_api_error_raises(self):
        reset({"tiktok:istorija": {"refresh_token": "R1", "access_token": "A1",
                                   "access_expires_at": int(time.time()) + 86000}})
        with mock.patch("requests.post", return_value=R({"error": {"code": "scope_not_authorized"}})):
            with self.assertRaises(RuntimeError):
                stats._tt("istorija")


class Manual(unittest.TestCase):
    def test_manual_channel_never_posts(self):
        from autopilot import cli
        chans = {"kombend": {"manual": True, "tracker_profiles": ["kombend"], "platforms": ["tiktok"]}}
        v = {"id": "k1", "profile": "kombend", "caption": "x", "autopilot": True, "scheduled": "2026-12-07 18:00 CET"}
        with mock.patch.object(store, "channels", return_value=chans), \
                mock.patch.object(store, "find_video", return_value=v), \
                mock.patch.object(store, "tracker", return_value={"videos": [v]}), \
                mock.patch.object(store, "channel_for_profile", return_value=("kombend", chans["kombend"])):
            self.assertEqual(cli.due(window_min=10 ** 6), [])
            with self.assertRaises(SystemExit):
                cli.post("k1", dry_run=True)


if __name__ == "__main__":
    unittest.main()
