import json
import pathlib
import unittest

import _env  # noqa: F401

from autopilot import playlists as P

CONF = json.loads((pathlib.Path(__file__).resolve().parent.parent / "playlists.json").read_text())


class Playlists(unittest.TestCase):
    def test_kampala_seasons_match_on_title_only(self):
        c = CONF["lovelies"]
        desc = "Start here: Kampala Hearts • Part 1: The Crash"  # episode links in descriptions
        self.assertEqual(P.keys_for(c, "x", "Kampala Hearts • S2 Part 3: The Offer 💔", desc), ["kampala-hearts-s2"])
        self.assertEqual(P.keys_for(c, "x", "Kampala Hearts • Part 3: Not Choir Practice", desc), ["kampala-hearts"])
        self.assertEqual(P.keys_for(c, "x", "Kampala Hearts S2 Special: Brian's Top Lies"), ["kampala-hearts-extras"])
        self.assertEqual(P.keys_for(c, "x", "How to know he's cheating: 3 signs", desc), [])
        self.assertEqual(P.keys_for(c, "x", "Where the Nile starts (Busoga fun)"), ["uganda-in-a-minute"])

    def test_part_order(self):
        titles = ["Kampala Hearts • S2 Part 10: X", "Kampala Hearts • S2 Part 2: Y", "Kampala Hearts • S2 Part 1: Z"]
        self.assertEqual(sorted(titles, key=P._part), titles[::-1])


if __name__ == "__main__":
    unittest.main()
