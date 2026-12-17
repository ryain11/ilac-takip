import unittest

from medassist.analyzer.matching import match_medication, strengths_conflict
from medassist.analyzer.normalizer import normalize_text
from tests.helpers import sample_catalog


class MatchingTests(unittest.TestCase):
    def setUp(self):
        self.catalog = {med.id: med for med in sample_catalog()}

    def test_exact_match_has_full_score(self):
        med = self.catalog[1]
        match = match_medication(med, normalize_text("AĞRIKES 500 MG TABLET"))
        self.assertEqual(match.source, "name")
        self.assertAlmostEqual(match.score, 1.0, places=3)
        self.assertFalse(match.strength_conflict)

    def test_partial_ocr_without_form_word_still_scores_high(self):
        med = self.catalog[1]
        match = match_medication(med, normalize_text("Ağrıkes 500 mg"))
        self.assertGreaterEqual(match.score, 0.9)
        self.assertFalse(match.strength_conflict)

    def test_alias_matches(self):
        med = self.catalog[1]
        match = match_medication(med, normalize_text("Parasetamol 500 mg"))
        self.assertEqual(match.source, "alias")
        self.assertGreaterEqual(match.score, 0.9)

    def test_ingredient_detected_separately(self):
        med = self.catalog[4]
        match = match_medication(med, normalize_text("Dekstrometorfan 100 ml"))
        self.assertEqual(match.source, "ingredient")
        self.assertGreaterEqual(match.ingredient_score, 0.9)
        self.assertLess(match.name_score, 0.5)

    def test_strength_conflict_detected(self):
        med = self.catalog[1]
        ocr_norm = normalize_text("Ağrıkes 1000 mg Tablet")
        self.assertTrue(strengths_conflict(med, ocr_norm))
        match = match_medication(med, ocr_norm)
        self.assertTrue(match.strength_conflict)

    def test_equivalent_strength_units_do_not_conflict(self):
        med = self.catalog[1]
        self.assertFalse(strengths_conflict(med, normalize_text("Ağrıkes 0.5 g Tablet")))


if __name__ == "__main__":
    unittest.main()
