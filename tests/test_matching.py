import unittest

from medassist.analyzer.matching import (
    barcode_keys,
    match_medication,
    strengths_conflict,
)
from medassist.analyzer.normalizer import normalize_text
from medassist.models import MedicationSnapshot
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
        self.assertEqual(match.source, "ingredient")
        self.assertGreaterEqual(match.ingredient_score, 0.9)
        self.assertLess(match.name_score, 0.5)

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

    def test_shared_strength_and_form_text_does_not_make_brands_similar(self):
        zoloft = MedicationSnapshot(
            id=20, name="Zoloft 40 mg Film Tablet", dosage_strength="40 mg"
        )
        match = match_medication(zoloft, normalize_text("Zocor 40 mg Film Tablet"))
        self.assertLess(match.score, 0.55)
        self.assertLess(match.name_score, 0.55)

    def test_combination_strength_conflict_detected(self):
        med = MedicationSnapshot(
            id=21, name="Augmentin 500/125 mg Tablet", dosage_strength="500/125 mg"
        )
        ocr_norm = normalize_text("Augmentin 875/125 mg Tablet")
        self.assertTrue(strengths_conflict(med, ocr_norm))
        self.assertFalse(
            strengths_conflict(med, normalize_text("Augmentin 500/125 mg Tablet"))
        )

    def test_percent_prefix_strength_conflict_detected(self):
        med = MedicationSnapshot(
            id=22, name="Betakrem %1 Krem", dosage_strength="%1"
        )
        self.assertTrue(strengths_conflict(med, normalize_text("Betakrem %2 Krem")))
        self.assertFalse(strengths_conflict(med, normalize_text("Betakrem %1 Krem")))

    def test_variant_word_missing_from_registered_name_is_flagged(self):
        parol = MedicationSnapshot(
            id=23, name="Parol 500 mg Tablet", dosage_strength="500 mg"
        )
        match = match_medication(parol, normalize_text("Parol Plus 500 mg Tablet"))
        self.assertTrue(match.variant_conflict)
        self.assertFalse(
            match_medication(parol, normalize_text("Parol 500 mg Tablet")).variant_conflict
        )
        plus = MedicationSnapshot(
            id=24,
            name="Parol 500 mg Tablet",
            dosage_strength="500 mg",
            aliases=("Parol Plus",),
        )
        self.assertFalse(
            match_medication(plus, normalize_text("Parol Plus 500 mg Tablet")).variant_conflict
        )

    def test_strength_read_requires_registered_strength_on_package(self):
        med = self.catalog[1]
        self.assertFalse(match_medication(med, normalize_text("Ağrıkes Tablet")).strength_read)
        self.assertTrue(match_medication(med, normalize_text("Ağrıkes 500 mg")).strength_read)

    def test_brand_alias_is_still_a_name_match(self):
        med = MedicationSnapshot(
            id=25,
            name="Ağrıkes 500 mg Tablet",
            active_ingredient="Parasetamol",
            dosage_strength="500 mg",
            aliases=("Agri Kes 500",),
        )
        match = match_medication(med, normalize_text("Agri Kes 500 mg"))
        self.assertEqual(match.source, "alias")
        self.assertGreaterEqual(match.name_score, 0.9)

    def test_barcode_keys_match_gtin14_and_ean13(self):
        self.assertTrue(barcode_keys("08690000000001") & barcode_keys("8690000000001"))
        self.assertTrue(
            barcode_keys("]d2010869000000000111725010110ABC")
            & barcode_keys("8690000000001")
        )
        self.assertFalse(barcode_keys("8690000000002") & barcode_keys("8690000000001"))


if __name__ == "__main__":
    unittest.main()
