"""Cost to make each video on the dashboard cards (autopilot/costs.py, costs.json; 2026-12-18)."""
import unittest

import _env  # noqa: F401  (test env before autopilot)

from autopilot import costs, publish_stats

RULES = [{"note_has": "elevenlabs", "usd": 0.15, "what": "11L"},
         {"note_has": "veo", "usd": 1.0, "what": "Veo"},
         {"profile": ["istorija"], "usd": 0.05, "what": "stills"}]


class Costs(unittest.TestCase):
    def test_own_cost_wins_and_rules_estimate(self):
        a = {"id": "a", "profile": "istorija", "cost": {"usd": 1.4, "what": "Kling"}}
        b = {"id": "b", "profile": "istorija", "note": "ElevenLabs Bill voice"}
        c = {"id": "c", "profile": "istorija", "note": "veoma lepo"}   # "veo" only as a whole word
        d = {"id": "d", "profile": "none"}
        e = {"id": "e", "profile": "istorija", "cost": 0.3}
        self.assertEqual(costs.of(a, rules=RULES), {"usd": 1.4, "what": "Kling", "est": False, "key": "a"})
        self.assertEqual(costs.of(b, rules=RULES)["usd"], 0.15)
        self.assertEqual(costs.of(c, rules=RULES)["what"], "stills")
        self.assertIsNone(costs.of(d, rules=RULES))
        self.assertEqual(costs.of(e, rules=RULES)["usd"], 0.3)

    def test_copy_takes_source_cost_and_key(self):
        src = {"id": "ist-kit", "profile": "istorija", "cost": 1.4}
        cp = {"id": "ifb-ist-kit", "profile": "istorija", "source_video": "ist-kit"}
        c = costs.of(cp, {"ist-kit": src}, RULES)
        self.assertEqual((c["usd"], c["key"], c["est"]), (1.4, "ist-kit", False))

    def test_attach_to_posted_rows(self):
        v = {"id": "v1", "profile": "istorija", "cost": 2.0,
             "publish": {"youtube": {"id": "YT1", "url": "https://youtube.com/shorts/YT1"},
                         "instagram": {"url": "https://www.instagram.com/reel/AbC/"}},
             "replaces_fb": {"id": "FB9"}}
        out = {"channels": {"istorija": {
            "youtube": [{"id": "YT1"}, {"id": "other"}],
            "instagram": [{"id": "1789", "url": "https://instagram.com/reel/AbC"}],
            "facebook": [{"id": "FB9"}],
            "tiktok": [{"id": "T5"}]}}}
        by = costs.attach(out, [v], {"v1": {"id": "T5"}})
        ch = out["channels"]["istorija"]
        self.assertEqual(by["v1"]["usd"], 2.0)
        self.assertEqual(ch["youtube"][0]["cost"]["usd"], 2.0)
        self.assertNotIn("cost", ch["youtube"][1])
        for p in ("instagram", "facebook", "tiktok"):
            self.assertEqual(ch[p][0]["cost"]["usd"], 2.0, p)

    def test_page_has_cost_label(self):
        page = publish_stats.render({"at": "2026-12-18T08:00", "channels": {}, "planned": [], "notes": []})
        self.assertIn("const COST=", page)
        self.assertIn("COST(x.cost)", page)
        self.assertIn("COST(r.cost)", page)


if __name__ == "__main__":
    unittest.main()
