"""Offline tests of audience.py: reading the three APIs, reuse, refusals and the dashboard tab."""
import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import _env  # noqa: F401  (test env before autopilot)

from autopilot import audience as au, publish_stats

NOW = datetime(2026, 12, 29, 6, 0, tzinfo=timezone.utc)
GOT = {"base": "followers", "country": [["RS", 80.0]], "city": [], "age": [], "gender": []}


def answers(*bodies, status=200):
    return mock.patch.object(au.requests, "get", side_effect=[
        mock.Mock(status_code=status, json=mock.Mock(return_value=b)) for b in bodies])


def ig(**vals):
    return {"data": [{"total_value": {"breakdowns": [{"results": [
        {"dimension_values": [k.replace("_", "-")], "value": v} for k, v in vals.items()]}]}}]}


class Readers(unittest.TestCase):
    def test_instagram_city_share_is_of_everybody(self):
        with answers(ig(RS=60, BA=40), ig(Belgrade=20), ig(a=1), ig(M=90, F=10)):
            got = au.instagram({"ig_user_id": "1", "page_token": "t"})
        self.assertEqual(got["country"], [["RS", 60.0], ["BA", 40.0]])
        self.assertEqual(got["city"], [["Belgrade", 20.0]])
        self.assertEqual(got["gender"], [["Men", 90.0], ["Women", 10.0]])

    def test_facebook_uses_newest_day_with_numbers(self):
        def body(*days):
            return {"data": [{"values": [{"value": d} for d in days]}]}
        with answers(body({"RS": 1}, {"RS": 3, "HR": 1}, {}), body({"Novi Sad, Serbia": 1})):
            got = au.facebook({"page_id": "1", "page_token": "t"})
        self.assertEqual(got["country"], [["RS", 75.0], ["HR", 25.0]])
        self.assertEqual(got["city"], [["Novi Sad, Serbia", 25.0]])

    def test_youtube(self):
        with answers({"rows": [["RS", 50], ["DE", 50]]}, {"rows": [["Belgrade", 10]]},
                     {"rows": [["age65-", 40.0], ["age18-24", 60.0]]}, {"rows": [["male", 100.0]]}):
            got = au.youtube("t")
        self.assertEqual(got["age"], [["18-24", 60.0], ["65+", 40.0]])
        self.assertEqual(got["city"], [["Belgrade", 10.0]])

    def test_reasons(self):
        for body, status, call, why in (
                ({"error": {"code": 10, "message": "x"}}, 400, lambda: au._meta("1", "t"), "permission"),
                ({"error": {"code": 100, "message": "x"}}, 400, lambda: au._meta("1", "t"), "error"),
                ({"error": {"message": "API has not been used in project 1"}}, 403, lambda: au._yt("t"), "api_off"),
                ({"error": {"message": "insufficient scopes"}}, 403, lambda: au._yt("t"), "permission")):
            with answers(body, status=status), self.assertRaises(au.Refused) as e:
                call()
            self.assertEqual(e.exception.why, why)


class Build(unittest.TestCase):
    def test_reuse_refusal_and_small(self):
        fresh = {"c": "a", "p": "facebook", "at": (NOW - timedelta(hours=2)).isoformat(), **GOT}
        stale = {**fresh, "p": "instagram", "at": (NOW - timedelta(hours=20)).isoformat()}
        never = mock.Mock(side_effect=AssertionError("must not be read"))
        no = mock.Mock(side_effect=au.Refused("permission"))
        rows = au.build({"followers": {"k": {"instagram": 1}}}, [fresh, stale], NOW, [
            ("a", "facebook", never), ("a", "instagram", no), ("k", "instagram", never), ("a", "youtube", lambda: GOT)])
        self.assertEqual(rows[0], fresh)
        self.assertEqual((rows[1]["country"], rows[1]["why"], rows[1]["at"]), (GOT["country"], "permission", stale["at"]))
        self.assertEqual(rows[2], {"c": "k", "p": "instagram", "why": "small"})
        self.assertEqual(rows[3]["country"], GOT["country"])
        no.side_effect = None
        no.return_value = GOT          # a refused row is tried again and loses its reason
        self.assertNotIn("why", au.build({}, [rows[1]], NOW, [("a", "instagram", no)])[0])


class Page(unittest.TestCase):
    def test_tab_in_page_and_not_in_glance(self):
        out = {"at": "2026-12-29T07:00", "channels": {}, "audience": []}
        self.assertIn("🌍 Audience", publish_stats.render(out))
        self.assertNotIn("audience", json.dumps(publish_stats.glance(out)))


if __name__ == "__main__":
    unittest.main()
