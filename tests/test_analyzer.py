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

    def test_result_is_serializable(self):
        result = self.analyzer.analyze(
            AnalysisRequest(ocr_text="Ağrıkes 500 mg Tablet"), self.catalog
        )
        payload = result.to_dict()
        self.assertEqual(payload["decision"], "match")
        self.assertEqual(payload["best_candidate"]["medication_id"], 1)


if __name__ == "__main__":
    unittest.main()
