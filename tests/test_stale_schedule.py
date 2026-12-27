"""2026-12-27 (Zaljubila se u Kineza, Istorija Dec 26): the Short went out twice on YouTube and never
on Facebook. An old private YouTube upload still had a publishAt for the slot, and a Facebook record
for a reel deleted at an old slot made the runner skip Facebook."""
import unittest
from unittest import mock

import _env  # noqa: F401

from autopilot import cli
from autopilot.publishers import youtube

V = {"id": "x", "scheduled": "2026-12-26 20:00 CET", "publish": {
    "facebook": {"status": "scheduled", "id": "1", "scheduled_for": "2026-12-09T20:00:00+01:00"},
    "instagram": {"status": "scheduled", "id": "2", "scheduled_for": "2026-12-26T20:00:00+01:00"},
    "youtube": {"status": "published", "id": "y"}}}


class Settled(unittest.TestCase):
    def test_old_slot_meta_schedule_is_not_done(self):
        self.assertFalse(cli.settled(V, "facebook"))

    def test_schedule_at_current_slot_is_done(self):
        self.assertTrue(cli.settled(V, "instagram"))
        self.assertTrue(cli.settled(V, "youtube"))
        self.assertFalse(cli.settled(V, "tiktok"))

    def test_no_scheduled_for_keeps_old_behaviour(self):
        v = {"scheduled": "2026-12-26 20:00 CET", "publish": {"facebook": {"status": "scheduled"}}}
        self.assertTrue(cli.settled(v, "facebook"))


class Resp:
    def __init__(self, data, code=200):
        self.data, self.status_code, self.text = data, code, ""

    def json(self):
        return self.data


class Unschedule(unittest.TestCase):
    def run_it(self, status):
        items = [{"snippet": {"title": "Zaljubila se  u Kineza", "resourceId": {"videoId": "old"}}},
                 {"snippet": {"title": "Nešto drugo", "resourceId": {"videoId": "other"}}}]

        def get(url, params=None, **kw):
            if url.endswith("/channels"):
                return Resp({"items": [{"contentDetails": {"relatedPlaylists": {"uploads": "UU"}}}]})
            if url.endswith("/playlistItems"):
                return Resp({"items": items})
            self.assertEqual(params["id"], "old")
            return Resp({"items": [{"id": "old", "status": status}]})
        put = mock.Mock(return_value=Resp({"status": {"privacyStatus": "private"}}))
        with mock.patch.object(youtube.requests, "get", side_effect=get), \
                mock.patch.object(youtube.requests, "put", put):
            return youtube.unschedule_old_copies("t", "Zaljubila se u Kineza"), put

    def test_takes_publish_at_off_private_copy(self):
        got, put = self.run_it({"privacyStatus": "private", "publishAt": "2026-12-26T19:00:00Z"})
        self.assertEqual(got, ["old"])
        self.assertNotIn("publishAt", put.call_args.kwargs["data"])

    def test_leaves_public_or_unscheduled_copies(self):
        for st in ({"privacyStatus": "public"}, {"privacyStatus": "private"}):
            got, put = self.run_it(st)
            self.assertEqual(got, [])
            put.assert_not_called()

    def test_never_raises(self):
        with mock.patch.object(youtube.requests, "get", side_effect=OSError("down")):
            self.assertEqual(youtube.unschedule_old_copies("t", "x"), [])


if __name__ == "__main__":
    unittest.main()
