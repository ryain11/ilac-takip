from pathlib import Path
import tempfile
import unittest

from medassist.analyzer.engine import AnalyzerConfig, MedicationAnalyzer
from medassist.analyzer.models import AnalysisRequest, Decision
from medassist.analyzer.ocr import (
    OcrResult,
    OcrUnavailableError,
    parse_tesseract_tsv,
)
from tests.helpers import sample_catalog


class FakeOcrEngine:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def extract(self, image_path):
        self.calls.append(Path(image_path))
        return self.result


class AnalyzerTests(unittest.TestCase):
    def setUp(self):
        self.catalog = sample_catalog()
        self.analyzer = MedicationAnalyzer()

    def test_exact_text_match(self):
        result = self.analyzer.analyze(
            AnalysisRequest(ocr_text="Ağrıkes 500 mg Tablet"), self.catalog
        )
        self.assertEqual(result.decision, Decision.MATCH)
        self.assertTrue(result.approval_allowed)
        self.assertIsNone(result.matches_expected)
        self.assertIsNotNone(result.best_candidate)
        self.assertEqual(result.best_candidate.medication_id, 1)
        self.assertGreaterEqual(result.confidence, 0.85)
        self.assertIn("name_match", result.reasons)

    def test_expected_match(self):
        result = self.analyzer.analyze(
            AnalysisRequest(
                ocr_text="Ağrıkes 500 mg Tablet", expected_medication_id=1
            ),
            self.catalog,
        )
        self.assertEqual(result.decision, Decision.MATCH)
        self.assertTrue(result.approval_allowed)
        self.assertTrue(result.matches_expected)
        self.assertIn("expected_medication_matched", result.reasons)

    def test_wrong_medication_is_mismatch(self):
        result = self.analyzer.analyze(
            AnalysisRequest(
                ocr_text="ŞekerDenge 10 mg Tablet", expected_medication_id=1
            ),
            self.catalog,
        )
        self.assertEqual(result.decision, Decision.MISMATCH)
        self.assertFalse(result.approval_allowed)
        self.assertFalse(result.matches_expected)
        self.assertEqual(result.best_candidate.medication_id, 2)
        self.assertIn("expected_medication_mismatch", result.reasons)

    def test_ingredient_only_match_is_never_approved(self):
        result = self.analyzer.analyze(
            AnalysisRequest(ocr_text="Dekstrometorfan 100 ml"), self.catalog
        )
        self.assertEqual(result.decision, Decision.UNCERTAIN)
        self.assertFalse(result.approval_allowed)
        self.assertIn("ingredient_only_match", result.reasons)
        self.assertLess(result.confidence, 0.85)

    def test_strength_conflict_is_uncertain(self):
        result = self.analyzer.analyze(
            AnalysisRequest(ocr_text="Ağrıkes 1000 mg Tablet"),
            self.catalog,
        )
        self.assertEqual(result.decision, Decision.UNCERTAIN)
        self.assertFalse(result.approval_allowed)
        self.assertIn("strength_conflict", result.reasons)
        self.assertLessEqual(result.confidence, 0.60)

    def test_low_ocr_confidence_blocks_approval(self):
        result = self.analyzer.analyze(
            AnalysisRequest(
                ocr_text="Ağrıkes 500 mg Tablet",
                ocr_confidence=0.4,
                expected_medication_id=1,
            ),
            self.catalog,
        )
        self.assertEqual(result.decision, Decision.UNCERTAIN)
        self.assertFalse(result.approval_allowed)
        self.assertIn("ocr_confidence_low", result.reasons)

    def test_barcode_match(self):
        result = self.analyzer.analyze(
            AnalysisRequest(barcode="869 000 000 0001"), self.catalog
        )
        self.assertEqual(result.decision, Decision.MATCH)
        self.assertTrue(result.approval_allowed)
        self.assertEqual(result.confidence, 1.0)
        self.assertEqual(result.best_candidate.medication_id, 1)
        self.assertIn("barcode_match", result.reasons)

    def test_barcode_mismatch_against_expected(self):
        result = self.analyzer.analyze(
            AnalysisRequest(barcode="8690000000002", expected_medication_id=1),
            self.catalog,
        )
        self.assertEqual(result.decision, Decision.MISMATCH)
        self.assertFalse(result.approval_allowed)
        self.assertFalse(result.matches_expected)
        self.assertIn("expected_medication_mismatch", result.reasons)

    def test_unknown_barcode_without_text(self):
        result = self.analyzer.analyze(
            AnalysisRequest(barcode="9999999999999"), self.catalog
        )
        self.assertEqual(result.decision, Decision.UNKNOWN)
        self.assertFalse(result.approval_allowed)
        self.assertIn("barcode_not_found", result.reasons)
        self.assertIn("no_text_extracted", result.reasons)

    def test_barcode_text_conflict_is_uncertain(self):
        result = self.analyzer.analyze(
            AnalysisRequest(
                barcode="8690000000001", ocr_text="ŞekerDenge 10 mg Tablet"
            ),
            self.catalog,
        )
        self.assertEqual(result.decision, Decision.UNCERTAIN)
        self.assertFalse(result.approval_allowed)
        self.assertIn("barcode_text_conflict", result.reasons)

    def test_barcode_strength_conflict_is_uncertain(self):
        result = self.analyzer.analyze(
            AnalysisRequest(
                barcode="8690000000001", ocr_text="Ağrıkes 1000 mg Tablet"
            ),
            self.catalog,
        )
        self.assertEqual(result.decision, Decision.UNCERTAIN)
        self.assertFalse(result.approval_allowed)
        self.assertIn("strength_conflict", result.reasons)

    def test_barcode_with_consistent_text_is_match(self):
        result = self.analyzer.analyze(
            AnalysisRequest(
                barcode="8690000000001",
                ocr_text="Ağrıkes 500 mg Tablet",
                expected_medication_id=1,
            ),
            self.catalog,
        )
        self.assertEqual(result.decision, Decision.MATCH)
        self.assertTrue(result.approval_allowed)
        self.assertEqual(result.best_candidate.medication_id, 1)
        self.assertIn("barcode_match", result.reasons)

    def test_ambiguous_similar_names_are_uncertain(self):
        from medassist.models import MedicationSnapshot

        catalog = [
            MedicationSnapshot(
                id=10,
                name="Denge 10 mg Tablet",
                dosage_strength="10 mg",
                active_ingredient="Etken A",
            ),
            MedicationSnapshot(
                id=11,
                name="Denge 10 mg Film Tablet",
                dosage_strength="10 mg",
                active_ingredient="Etken B",
            ),
        ]
        result = self.analyzer.analyze(
            AnalysisRequest(ocr_text="Denge 10 mg Tablet"), catalog
        )
        self.assertEqual(result.decision, Decision.UNCERTAIN)
        self.assertFalse(result.approval_allowed)
        self.assertIn("ambiguous_candidates", result.reasons)

    def test_gibberish_is_unknown(self):
        result = self.analyzer.analyze(
            AnalysisRequest(ocr_text="zzzz yyyy qqqq"), self.catalog
        )
        self.assertEqual(result.decision, Decision.UNKNOWN)
        self.assertFalse(result.approval_allowed)
        self.assertIsNone(result.best_candidate)

    def test_empty_text_is_unknown(self):
        result = self.analyzer.analyze(AnalysisRequest(ocr_text=""), self.catalog)
        self.assertEqual(result.decision, Decision.UNKNOWN)
        self.assertIn("no_text_extracted", result.reasons)

    def test_expected_medication_must_exist(self):
        with self.assertRaises(ValueError):
            self.analyzer.analyze(
                AnalysisRequest(ocr_text="Ağrıkes", expected_medication_id=9999),
                self.catalog,
            )

    def test_image_without_ocr_engine_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "box.jpg"
            path.write_bytes(b"not-an-image")
            with self.assertRaises(OcrUnavailableError):
                self.analyzer.analyze(
                    AnalysisRequest(image_path=str(path)), self.catalog
                )

    def test_image_uses_configured_ocr_engine(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "box.jpg"
            path.write_bytes(b"placeholder")
            engine = FakeOcrEngine(
                OcrResult(text="Ağrıkes 500 mg Tablet", confidence=0.98)
            )
            analyzer = MedicationAnalyzer(
                config=AnalyzerConfig(enable_image_quality_check=False),
                ocr_engine=engine,
            )
            result = analyzer.analyze(
                AnalysisRequest(image_path=str(path)), self.catalog
            )
            self.assertEqual(engine.calls, [path])
            self.assertEqual(result.decision, Decision.MATCH)
            self.assertTrue(result.approval_allowed)
            self.assertEqual(result.source, "image")
            self.assertEqual(result.image_ref, str(path))
            self.assertEqual(result.ocr_confidence, 0.98)

    def test_bad_image_quality_blocks_approval(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "blank.png"
            Image.new("RGB", (80, 80), color="black").save(path)
            result = self.analyzer.analyze(
                AnalysisRequest(
                    image_path=str(path),
                    ocr_text="Ağrıkes 500 mg Tablet",
                    expected_medication_id=1,
                ),
                self.catalog,
            )
            self.assertEqual(result.decision, Decision.UNCERTAIN)
            self.assertFalse(result.approval_allowed)
            self.assertIn("image_quality_low", result.reasons)
            self.assertIn("image_too_small", result.reasons)

    def test_tesseract_tsv_keeps_lines_and_confidence(self):
        rows = [
            "level\tpage\tblock\tpar\tline\tword\tleft\ttop\twidth\theight\tconf\ttext",
            "4\t1\t1\t1\t1\t0\t0\t0\t1\t1\t-1\t",
            "5\t1\t1\t1\t1\t1\t0\t0\t1\t1\t90\tAğrıkes",
            "5\t1\t1\t1\t2\t1\t0\t0\t1\t1\t60\t500",
        ]
        result = parse_tesseract_tsv("\n".join(rows))
        self.assertEqual(result.text, "Ağrıkes\n500")
        self.assertAlmostEqual(result.confidence, 0.81)

    def test_similar_brand_with_shared_strength_is_not_approved(self):
        from medassist.models import MedicationSnapshot

        catalog = [
            MedicationSnapshot(
                id=30, name="Zoloft 40 mg Film Tablet", dosage_strength="40 mg"
            ),
            MedicationSnapshot(
                id=31, name="Zocor 40 mg Film Tablet", dosage_strength="40 mg"
            ),
        ]
        result = self.analyzer.analyze(
            AnalysisRequest(ocr_text="Zocor 40 mg Film Tablet", expected_medication_id=30),
            catalog,
        )
        self.assertEqual(result.decision, Decision.MISMATCH)
        self.assertFalse(result.approval_allowed)

    def test_combination_strength_mismatch_is_not_approved(self):
        from medassist.models import MedicationSnapshot

        catalog = [
            MedicationSnapshot(
                id=40, name="Augmentin 500/125 mg Tablet", dosage_strength="500/125 mg"
            ),
            MedicationSnapshot(
                id=41, name="Augmentin 875/125 mg Tablet", dosage_strength="875/125 mg"
            ),
        ]
        result = self.analyzer.analyze(
            AnalysisRequest(
                ocr_text="Augmentin 875/125 mg Tablet", expected_medication_id=40
            ),
            catalog,
        )
        self.assertEqual(result.decision, Decision.MISMATCH)
        self.assertFalse(result.approval_allowed)
        self.assertEqual(result.best_candidate.medication_id, 41)

    def test_percent_strength_mismatch_is_not_approved(self):
        from medassist.models import MedicationSnapshot

        catalog = [
            MedicationSnapshot(
                id=50, name="Betakrem %1 Krem", dosage_strength="%1", pharmaceutical_form="Krem"
            ),
            MedicationSnapshot(
                id=51, name="Betakrem %2 Krem", dosage_strength="%2", pharmaceutical_form="Krem"
            ),
        ]
        result = self.analyzer.analyze(
            AnalysisRequest(ocr_text="Betakrem %2 Krem", expected_medication_id=50),
            catalog,
        )
        self.assertNotEqual(result.decision, Decision.MATCH)
        self.assertFalse(result.approval_allowed)

    def test_turkish_thousands_strength_is_not_confused_with_one(self):
        from medassist.models import MedicationSnapshot

        catalog = [
            MedicationSnapshot(
                id=60, name="Vitamin D 1.000 IU Tablet", dosage_strength="1.000 IU"
            ),
        ]
        result = self.analyzer.analyze(
            AnalysisRequest(ocr_text="Vitamin D 1 IU Tablet", expected_medication_id=60),
            catalog,
        )
        self.assertFalse(result.approval_allowed)
        self.assertIn("strength_conflict", result.reasons)

    def test_variant_product_is_not_approved_for_base_name(self):
        from medassist.models import MedicationSnapshot

        catalog = [
            MedicationSnapshot(
                id=70, name="Parol 500 mg Tablet", dosage_strength="500 mg"
            ),
        ]
        result = self.analyzer.analyze(
            AnalysisRequest(
                ocr_text="Parol Plus 500 mg Tablet", expected_medication_id=70
            ),
            catalog,
        )
        self.assertNotEqual(result.decision, Decision.MATCH)
        self.assertFalse(result.approval_allowed)
        self.assertIn("variant_conflict", result.reasons)

    def test_ingredient_alias_text_is_not_approved(self):
        result = self.analyzer.analyze(
            AnalysisRequest(
                ocr_text="Parasetamol 500 mg", expected_medication_id=1
            ),
            self.catalog,
        )
        self.assertFalse(result.approval_allowed)
        self.assertNotEqual(result.decision, Decision.MATCH)
        self.assertIn("ingredient_only_match", result.reasons)

    def test_brand_without_strength_is_uncertain(self):
        result = self.analyzer.analyze(
            AnalysisRequest(ocr_text="Ağrıkes Tablet", expected_medication_id=1),
            self.catalog,
        )
        self.assertEqual(result.decision, Decision.UNCERTAIN)
        self.assertFalse(result.approval_allowed)
        self.assertIn("strength_not_read", result.reasons)

    def test_correct_text_with_other_products_barcode_is_uncertain(self):
        from medassist.models import MedicationSnapshot

        catalog = [
            MedicationSnapshot(
                id=80,
                name="Ağrıkes 500 mg Tablet",
                dosage_strength="500 mg",
                barcodes=("8690000000080",),
            ),
            MedicationSnapshot(
                id=81,
                name="Başka 500 mg Tablet",
                dosage_strength="500 mg",
                barcodes=("8690000000081",),
            ),
        ]
        result = self.analyzer.analyze(
            AnalysisRequest(
                barcode="8690000000081",
                ocr_text="Ağrıkes 500 mg Tablet",
                expected_medication_id=81,
            ),
            catalog,
        )
        self.assertEqual(result.decision, Decision.UNCERTAIN)
        self.assertFalse(result.approval_allowed)
        self.assertIn("barcode_text_conflict", result.reasons)

    def test_correct_text_with_low_ocr_confidence_and_other_barcode_is_uncertain(self):
        result = self.analyzer.analyze(
            AnalysisRequest(
                barcode="8690000000002",
                ocr_text="Ağrıkes 500 mg Tablet",
                ocr_confidence=0.0,
            ),
            self.catalog,
        )
        self.assertFalse(result.approval_allowed)
        self.assertIn("barcode_text_conflict", result.reasons)

    def test_non_finite_ocr_confidence_is_rejected(self):
        for value in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    self.analyzer.analyze(
                        AnalysisRequest(
                            ocr_text="Ağrıkes 500 mg Tablet", ocr_confidence=value
                        ),
                        self.catalog,
                    )

    def test_sentence_punctuation_does_not_block_match(self):
        result = self.analyzer.analyze(
            AnalysisRequest(ocr_text="Ağrıkes. 500 mg.", expected_medication_id=1),
            self.catalog,
        )
        self.assertEqual(result.decision, Decision.MATCH)
        self.assertTrue(result.approval_allowed)

    def test_gs1_datamatrix_scan_matches_stored_barcode(self):
        result = self.analyzer.analyze(
            AnalysisRequest(
                barcode="]d2010869000000000111725010110ABC",
                expected_medication_id=1,
            ),
            self.catalog,
        )
        self.assertEqual(result.decision, Decision.MATCH)
        self.assertTrue(result.approval_allowed)
        self.assertEqual(result.best_candidate.medication_id, 1)

    def test_also_due_medication_is_not_a_mismatch(self):
        result = self.analyzer.analyze(
            AnalysisRequest(
                barcode="8690000000002",
                expected_medication_id=1,
                also_due_medication_ids=(2,),
            ),
            self.catalog,
        )
        self.assertEqual(result.decision, Decision.MATCH)
        self.assertTrue(result.approval_allowed)
        self.assertFalse(result.matches_expected)
        self.assertIn("also_due_medication", result.reasons)
        self.assertNotIn("expected_medication_mismatch", result.reasons)

    def test_also_due_medication_matched_by_text(self):
        result = self.analyzer.analyze(
            AnalysisRequest(
                ocr_text="ŞekerDenge 10 mg Tablet",
                expected_medication_id=1,
                also_due_medication_ids=(2,),
            ),
            self.catalog,
        )
        self.assertEqual(result.decision, Decision.MATCH)
        self.assertIn("also_due_medication", result.reasons)

    def test_unknown_also_due_medication_is_rejected(self):
        with self.assertRaises(ValueError):
            self.analyzer.analyze(
                AnalysisRequest(
                    ocr_text="Ağrıkes 500 mg Tablet", also_due_medication_ids=(9999,)
                ),
                self.catalog,
            )

    def test_result_is_serializable(self):
        result = self.analyzer.analyze(
            AnalysisRequest(ocr_text="Ağrıkes 500 mg Tablet"), self.catalog
        )
        payload = result.to_dict()
        self.assertEqual(payload["decision"], "match")
        self.assertEqual(payload["best_candidate"]["medication_id"], 1)


if __name__ == "__main__":
    unittest.main()
