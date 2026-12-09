"""Offline tests for autopilot.seo (autocomplete is faked)."""
import unittest

import _env  # noqa: F401
from autopilot import seo


def fake(src, q, lang):
    return {"youtube": ["imt traktori prodaja", "imt traktor 539", "recept za kolac"],
            "google": ["imt traktori prodaja", "imt traktori cena"],
            "bing": [], "ddg": ["imt traktor"]}[src]


class SeoTest(unittest.TestCase):
    def test_suggest_ranks_shared_phrases_first_and_drops_off_topic(self):
        out = [x["phrase"] for x in seo.suggest("imt traktor", fetch=fake)]
        self.assertEqual(out[0], "imt traktori prodaja")
        self.assertNotIn("recept za kolac", out)

    def test_norm_handles_diacritics_and_cyrillic(self):
        self.assertEqual(seo.norm("Šta ćeš, đačе"), seo.norm("sta ces djace"))
        self.assertEqual(seo.norm("трактор"), "traktor")

    def test_check_matches_inflections_and_flags_gaps(self):
        ph = ["imt traktor", "polovni traktori"]
        ok = seo.check("Najbolji IMT traktori do 10.000 evra #imt", ph, "TOP 5 IMT TRAKTORA", "IMT traktor je...")
        self.assertTrue(ok["ok"], ok)
        bad = seo.check("Gledaj ovo #a #b #c #d #e #f", ph, "Wow", "Pa dobro")
        self.assertEqual(len(bad["problems"]), 4)
        self.assertFalse(seo.check("x", [])["ok"])

    def test_script_texts_variants(self):
        h, v = seo.script_texts({"hooks": ["CHOSEN shock fact: Glista u bašti?", "q: x"],
                                 "shots": [{"line": "Prva."}, {"line": "Druga."}]})
        self.assertEqual((h, v), ("Glista u bašti?", "Prva. Druga."))


if __name__ == "__main__":
    unittest.main()
