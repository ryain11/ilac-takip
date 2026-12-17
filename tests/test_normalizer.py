import unittest

from medassist.analyzer.normalizer import (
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


if __name__ == "__main__":
    unittest.main()
