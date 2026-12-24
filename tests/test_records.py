"""Records tab (2026-12-24): paid boosts come from promoted.json and the tab ships in the page."""
import json
import unittest
from unittest import mock

import _env  # noqa: F401  (test env before autopilot)

from autopilot import publish_stats, store


class Records(unittest.TestCase):
    def test_promoted_file_is_valid(self):
        rows = store.load_json(publish_stats.PROMOTED)["videos"]
        self.assertTrue(rows)
        for x in rows:
            self.assertIn(x["platform"], ("facebook", "instagram", "youtube", "tiktok"))
            self.assertTrue(str(x["id"]).strip())

    def test_add_promoted(self):
        data = {"videos": [{"platform": "tiktok", "id": 123, "what": "x"}, {"platform": "tiktok"}]}
        out = {}
        with mock.patch.object(store, "load_json", return_value=data):
            publish_stats.add_promoted(out)
        self.assertEqual(out["promoted"], [{"platform": "tiktok", "id": "123"}])
        with mock.patch.object(store, "load_json", return_value=None):
            publish_stats.add_promoted(out)
        self.assertEqual(out["promoted"], [])

    def test_tab_in_page(self):
        page = publish_stats.render({"at": "2026-12-24T12:00:00Z", "channels": {}, "promoted": []})
        self.assertIn('"records"', page)
        self.assertIn("function renderRecords()", page)
        self.assertIn("🏆 Records", page)


if __name__ == "__main__":
    unittest.main()
