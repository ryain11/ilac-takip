import unittest

from medassist.analyzer.normalizer import (
    extract_gtin,
    extract_strengths,
    normalize_identifier,
    normalize_text,
)


class NormalizerTests(unittest.TestCase):
    def test_turkish_characters_and_case_are_folded(self):
        self.assertEqual(
            normalize_text("Ağrıkes 500MG Tablet"), "agrikes 500 mg tablet"
        )
        self.assertEqual(normalize_text("İLAÇ ŞURUP"), "ilac surup")
        self.assertEqual(normalize_text("ÖKSÜRÜK"), "oksuruk")
        self.assertEqual(normalize_text("ŞekerDenge 10 mg"), "sekerdenge 10 mg")

    def test_decimal_comma_and_spacing(self):
        self.assertEqual(normalize_text("0,5 g"), "0.5 g")
        self.assertEqual(normalize_text("  Parol   500   MG "), "parol 500 mg")

    def test_identifier_normalization(self):
        self.assertEqual(normalize_identifier(" 869 000 000 0001 "), "8690000000001")
        self.assertEqual(normalize_identifier("abc-123"), "ABC-123")
        self.assertEqual(normalize_identifier(None), "")

    def test_strength_extraction_with_unit_conversion(self):
        self.assertEqual(extract_strengths(normalize_text("500MG")), {"mg:500"})
        self.assertEqual(extract_strengths(normalize_text("0.5 g")), {"mg:500"})
        self.assertEqual(extract_strengths(normalize_text("1000 mcg")), {"mg:1"})
        self.assertEqual(extract_strengths(normalize_text("100 ml")), {"ml:100"})
        self.assertEqual(extract_strengths(normalize_text("1 l")), {"ml:1000"})
        self.assertEqual(extract_strengths(normalize_text("20 IU")), {"iu:20"})
        self.assertEqual(
            extract_strengths(normalize_text("500 mg / 10 mg")),
            {"mg:500", "mg:10"},
        )

    def test_no_strength_returns_empty(self):
        self.assertEqual(extract_strengths(normalize_text("Ağrıkes Tablet")), set())

    def test_turkish_thousands_separator(self):
        self.assertEqual(normalize_text("1.000 mg"), "1000 mg")
        self.assertEqual(extract_strengths(normalize_text("1.000 mg")), {"mg:1000"})
        self.assertEqual(
            extract_strengths(normalize_text("1.000.000 IU")), {"iu:1000000"}
        )
        self.assertEqual(extract_strengths(normalize_text("0.125 mg")), {"mg:0.125"})

    def test_sentence_punctuation_is_dropped(self):
        self.assertEqual(normalize_text("Ağrıkes. 500 mg."), "agrikes 500 mg")
        self.assertEqual(normalize_text("Ağrıkes 0.5 g."), "agrikes 0.5 g")

    def test_combination_strengths_are_all_extracted(self):
        self.assertEqual(
            extract_strengths(normalize_text("Augmentin 875/125 mg")),
            {"mg:875", "mg:125"},
        )
        self.assertEqual(
            extract_strengths(normalize_text("Augmentin 875 / 125 mg")),
            {"mg:875", "mg:125"},
        )

    def test_percent_prefix_strength(self):
        self.assertEqual(extract_strengths(normalize_text("Krem %2")), {"%:2"})
        self.assertEqual(extract_strengths(normalize_text("2% Krem")), {"%:2"})

    def test_gtin_from_gs1_scan(self):
        self.assertEqual(
            extract_gtin("]d2010869000000000111725010110ABC"), "08690000000001"
        )
        self.assertEqual(
            extract_gtin("(01)08690000000001(17)250101(10)ABC"), "08690000000001"
        )
        self.assertIsNone(extract_gtin("8690000000001"))
        self.assertIsNone(extract_gtin(None))


if __name__ == "__main__":
    unittest.main()
