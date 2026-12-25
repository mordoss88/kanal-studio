"""Offline tests of fans.py: the ranking, the private cache, YouTube subscribers and the dashboard tab."""
import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import _env  # noqa: F401  (test env before autopilot)

from autopilot import breakout, fans, publish_stats, top_comments as tc

NOW = datetime(2026, 12, 25, 15, 0, tzinfo=timezone.utc)


def c(cid, by, days=1, likes=0):
    return {"id": cid, "text": "t", "likes": likes, "at": (NOW - timedelta(days=days)).isoformat(), "by": by,
            "reply": False, "uid": by and "U" + by, "url": by and "https://x/" + by}


def stats(count=3):
    return {"channels": {"istorija": {"youtube": [{"id": "y1", "at": NOW.isoformat(), "comments": count}]}}}


class People(unittest.TestCase):
    def test_ranked_per_window_across_posts(self):
        cache = {"istorija|youtube|1": fans.tally([c("1", "ana", 1, 3), c("2", "bo", 20), c("3", "bo", 20)]),
                 "istorija|youtube|2": fans.tally([c("4", "bo", 2), c("5", "ana", 3), c("6", "once", 1)]),
                 "istorija|facebook|3": fans.tally([c("7", ""), c("8", "")])}
        lists, nameless = fans.people(cache, NOW)
        self.assertEqual([(f["by"], f["n"], f["likes"]) for f in lists["0"]], [("bo", 3, 0), ("ana", 2, 3)])
        self.assertEqual([f["by"] for f in lists["7"]], ["ana"])
        self.assertEqual(lists["1"], [])
        self.assertEqual(nameless, {"istorija": 2})

    def test_own_pages_are_not_fans(self):
        cache = {"poljoprivreda|facebook|1": fans.tally([c("1", "Istorija bez filtera"), c("2", "Istorija bez filtera"),
                                                         c("3", "ana"), c("4", "ana")])}
        self.assertIn("istorija bez filtera", fans.own_ids())
        self.assertEqual([f["by"] for f in fans.people(cache, NOW)[0]["0"]], ["ana"])


class Cache(unittest.TestCase):
    def test_build_fills_cache_and_reads_only_what_is_missing(self):
        calls = []

        def yt(pid):
            calls.append(pid)
            return [c("1", "ana", likes=2), c("2", "ana")]
        readers, cache = {"istorija": {"youtube": yt}}, {}
        res = tc.build(stats(), None, NOW, readers, cache)
        self.assertEqual(len(cache["istorija|youtube|y1"]["Uana"][2]), 2)
        self.assertNotIn("uid", res["items"][0])
        self.assertNotIn("url", res["items"][0])
        tc.build(stats(), res, NOW, readers, cache)
        self.assertEqual(calls, ["y1"])
        tc.build(stats(), res, NOW, readers, {})   # not in the cache yet: read once more
        self.assertEqual(calls, ["y1", "y1"])

    def test_unreadable_cache_keeps_last_list_and_is_not_replaced(self):
        old = {"people": {"0": [{"by": "ana"}]}, "nameless": {}, "subs": [{"by": "s"}]}
        out = {"channels": {}}
        with mock.patch.object(breakout, "fetch_stats", return_value={"fans": old}), \
             mock.patch.object(fans, "load", side_effect=RuntimeError("https://signed?secret")), \
             mock.patch.object(fans, "save") as save, mock.patch.object(fans, "subscribers", return_value=[]):
            publish_stats.top_comments(out)
        save.assert_not_called()
        self.assertEqual(out["fans"]["people"], old["people"])
        self.assertNotIn("signed", " ".join(out["notes"]))


class Paging(unittest.TestCase):
    def test_instagram_follows_next_page(self):
        def row(i):
            return {"id": str(i), "text": "a", "username": "ana"}
        with mock.patch.object(tc.requests, "get") as g:
            g.return_value.json.side_effect = [{"data": [row(1)], "paging": {"next": "https://n"}}, {"data": [row(2)]}]
            got = tc.ig_comments({"page_token": "t"}, "m")
        self.assertEqual([x["id"] for x in got], ["1", "2"])
        self.assertEqual(got[0]["url"], "https://www.instagram.com/ana/")


class Subscribers(unittest.TestCase):
    def test_reads_public_subscribers(self):
        body = {"items": [{"snippet": {"publishedAt": "2026-12-24T10:00:00Z"},
                           "subscriberSnippet": {"title": "Ana", "channelId": "UC1"}}]}
        with mock.patch.object(fans.requests, "get") as g:
            g.return_value.json.return_value = body
            got = fans.yt_subscribers("tok")
        self.assertEqual(got, [{"by": "Ana", "at": "2026-12-24T10:00:00Z", "url": "https://www.youtube.com/channel/UC1"}])


class Page(unittest.TestCase):
    def test_tab_in_page_and_not_in_glance(self):
        out = {"at": "2026-12-25T16:00", "channels": {}, "fans": {"people": {}, "subs": []}}
        self.assertIn("⭐ Top fans", publish_stats.render(out))
        self.assertNotIn("fans", json.dumps(publish_stats.glance(out)))


if __name__ == "__main__":
    unittest.main()
