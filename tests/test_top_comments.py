"""Offline tests of top_comments.py: what gets read again, what is kept, and the dashboard tab."""
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import _env  # noqa: F401  (test env before autopilot)

from autopilot import publish_stats, top_comments as tc

NOW = datetime(2026, 12, 16, 15, 0, tzinfo=timezone.utc)


def iso(d):
    return (NOW - d).isoformat(timespec="minutes")


def stats():
    return {"channels": {
        "istorija": {
            "facebook": [{"id": "f1", "at": iso(timedelta(days=30)), "comments": 3},
                         {"id": "f2", "at": iso(timedelta(days=1)), "comments": 0}],
            "youtube": [{"id": "y1", "at": iso(timedelta(days=2)), "comments": 2},
                        {"id": "y2", "publish_at": "2026-12-20T10:00:00Z", "comments": 1}],
            "tiktok": [{"id": "t1", "at": iso(timedelta(days=1)), "comments": 9}]}}}


def c(cid, likes, ago=timedelta(hours=1)):
    return {"id": cid, "text": f"text {cid}", "likes": likes, "at": iso(ago), "by": "x", "reply": False}


class Due(unittest.TestCase):
    def test_rules(self):
        old = {"at": iso(timedelta(days=30)), "comments": 3}
        new = {"at": iso(timedelta(days=1)), "comments": 3}
        self.assertTrue(tc.due(old, None, NOW))
        self.assertTrue(tc.due(old, [2, iso(timedelta(hours=1))], NOW))      # count changed
        self.assertFalse(tc.due(old, [3, iso(timedelta(hours=5))], NOW))     # old post, read 5 h ago
        self.assertTrue(tc.due(old, [3, iso(timedelta(hours=25))], NOW))     # stale
        self.assertTrue(tc.due(new, [3, iso(timedelta(hours=4))], NOW))      # recent post, likes still coming
        self.assertFalse(tc.due(new, [3, iso(timedelta(hours=1))], NOW))


class Build(unittest.TestCase):
    def test_reads_only_due_posts_and_keeps_the_rest(self):
        calls = []

        def fb(pid):
            calls.append(("facebook", pid))
            return [c("a", 5), c("b", 0), c("c", 2)]

        def yt(pid):
            calls.append(("youtube", pid))
            return [c("y", 7)]

        readers = {"istorija": {"facebook": fb, "youtube": yt}}
        res = tc.build(stats(), None, NOW, readers)
        # f2 has no comments, y2 is not out yet, TikTok has no reader
        self.assertEqual(sorted(calls), [("facebook", "f1"), ("youtube", "y1")])
        self.assertEqual([(x["id"], x["likes"], x["p"], x["post"]) for x in res["items"]],
                         [("y", 7, "youtube", "y1"), ("a", 5, "facebook", "f1"), ("c", 2, "facebook", "f1")])
        # next run 1 h later: nothing changed, nothing read, same items
        calls.clear()
        res2 = tc.build(stats(), res, NOW + timedelta(hours=1), readers)
        self.assertEqual(calls, [])
        self.assertEqual(res2["items"], res["items"])
        self.assertEqual(res2["fetched"], 0)

    def test_failed_read_keeps_last_comments(self):
        ok = {"istorija": {"facebook": lambda pid: [c("a", 5)], "youtube": lambda pid: []}}
        first = tc.build(stats(), None, NOW, ok)

        def boom(pid):
            raise RuntimeError("rate limit")
        bad = {"istorija": {"facebook": boom, "youtube": lambda pid: []}}
        out = stats()
        out["channels"]["istorija"]["facebook"][0]["comments"] = 4   # changed, so it is read again
        res = tc.build(out, first, NOW, bad)
        self.assertEqual([x["id"] for x in res["items"]], ["a"])
        self.assertIn("rate limit", out["notes"][0])


class Readers(unittest.TestCase):
    def test_youtube_skips_own_replies(self):
        body = {"items": [{"snippet": {"channelId": "ME", "topLevelComment": {"id": "1", "snippet": {
            "textDisplay": "great", "likeCount": 4, "publishedAt": "2026-12-15T10:00:00Z",
            "authorDisplayName": "Ana", "authorChannelId": {"value": "U1"}}}},
            "replies": {"comments": [{"id": "2", "snippet": {"textDisplay": "thanks", "likeCount": 9,
                                                              "authorChannelId": {"value": "ME"}}}]}}]}
        with mock.patch.object(tc.requests, "get") as g:
            g.return_value.json.return_value = body
            got = tc.yt_comments("tok", "v")
        self.assertEqual([(x["id"], x["likes"], x["by"]) for x in got], [("1", 4, "Ana")])

    def test_facebook_skips_page_and_hidden(self):
        body = {"data": [{"id": "1", "message": "hi", "like_count": 2, "from": {"id": "U", "name": "Bo"}},
                         {"id": "2", "message": "us", "like_count": 8, "from": {"id": "PAGE"}},
                         {"id": "3", "message": "bad", "like_count": 1, "is_hidden": True}]}
        with mock.patch.object(tc.requests, "get") as g:
            g.return_value.json.return_value = body
            got = tc.fb_comments({"page_id": "PAGE", "page_token": "t"}, "p")
        self.assertEqual([(x["id"], x["by"]) for x in got], [("1", "Bo")])


class Page(unittest.TestCase):
    def test_tab_and_filter_in_page(self):
        html = publish_stats.render({"at": "2026-12-16T16:00", "channels": {}, "top_comments": {"items": []}})
        self.assertIn("💬 Top comments", html)
        self.assertIn("<select id=crange>", html)
        self.assertIn("function renderComments()", html)

    def test_glance_leaves_comments_out(self):
        out = {"at": "x", "channels": {}, "top_comments": {"items": [c("a", 1)]}}
        self.assertNotIn("top_comments", publish_stats.glance(out))


if __name__ == "__main__":
    unittest.main()
