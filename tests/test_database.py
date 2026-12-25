import sqlite3
import tempfile
import unittest
from pathlib import Path

from medassist.analyzer.engine import MedicationAnalyzer
from medassist.analyzer.models import AnalysisRequest
from medassist.db.database import Database
from medassist.db.repository import (
    AlertRepository,
    AnalysisRepository,
    IntakeRepository,
    MedicationRepository,
    PatientRepository,
    ScheduleRepository,
)


class DatabaseTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test.db"
        self.db = Database(self.db_path)
        self.db.initialize()

    def tearDown(self):
        self._tmp.cleanup()


class SchemaAndMedicationTests(DatabaseTestCase):
    def test_initialize_is_idempotent_and_records_schema_version(self):
        self.db.initialize()
        self.assertTrue(self.db.is_initialized())
        self.assertEqual(self.db.schema_version(), 1)
        with self.db.connect() as conn:
            tables = {
                row["name"]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
        for expected in (
            "medications",
            "medication_identifiers",
            "patients",
            "caregivers",
            "caregiver_links",
            "medication_schedules",
            "analysis_events",
            "intake_logs",
            "alerts",
        ):
            self.assertIn(expected, tables)

    def test_medication_crud_and_identifiers(self):
        repo = MedicationRepository(self.db)
        med_id = repo.create(
            name="Ağrıkes 500 mg Tablet",
            active_ingredient="Parasetamol",
            dosage_strength="500 mg",
            pharmaceutical_form="Tablet",
            identifiers=[
                ("barcode", "8690000000001"),
                ("name_alias", "Parasetamol 500 mg"),
            ],
        )
        self.assertEqual(med_id, 1)
        medication = repo.get(med_id)
        self.assertEqual(medication["normalized_name"], "agrikes 500 mg tablet")
        self.assertEqual(len(medication["identifiers"]), 2)
        self.assertEqual(repo.find_by_barcode("869 000 000 0001")["id"], med_id)

        catalog = repo.catalog()
        self.assertEqual(len(catalog), 1)
        self.assertEqual(catalog[0].barcodes, ("8690000000001",))
        self.assertEqual(catalog[0].aliases, ("Parasetamol 500 mg",))

        with self.assertRaises(ValueError):
            repo.create(name="Ağrıkes 500 mg Tablet")
        with self.assertRaises(ValueError):
            repo.add_identifier(med_id, "barcode", "8690000000001")
        with self.assertRaises(ValueError):
            repo.add_identifier(med_id, "unknown_type", "x")
        with self.assertRaises(ValueError):
            repo.add_identifier(999, "barcode", "123")

    def test_patient_caregiver_link_and_schedule(self):
        patients = PatientRepository(self.db)
        meds = MedicationRepository(self.db)
        schedules = ScheduleRepository(self.db)

        patient_id = patients.create_patient("Ayşe Yılmaz", birth_date="1950-04-12")
        caregiver_id = patients.create_caregiver(
            "Mehmet Yılmaz", phone="+900000000001"
        )
        patients.link_caregiver(patient_id, caregiver_id, "oğul")
        linked = patients.list_caregivers_for_patient(patient_id)
        self.assertEqual(len(linked), 1)
        self.assertEqual(linked[0]["relationship"], "oğul")

        med_id = meds.create(
            name="ŞekerDenge 10 mg Tablet", dosage_strength="10 mg"
        )
        schedule_id = schedules.create_schedule(
            patient_id=patient_id,
            medication_id=med_id,
            times_of_day=["08:00", "20:00"],
            start_date="2026-01-01",
            dose_amount="1 tablet",
        )
        schedule = schedules.get_schedule(schedule_id)
        self.assertEqual(schedule["times_of_day"], ["08:00", "20:00"])
        self.assertEqual(schedule["dose_amount"], "1 tablet")

        with self.assertRaises(ValueError):
            schedules.create_schedule(
                patient_id=patient_id,
                medication_id=med_id,
                times_of_day=["25:00"],
                start_date="2026-01-01",
            )
        with self.assertRaises(ValueError):
            schedules.create_schedule(
                patient_id=patient_id,
                medication_id=med_id,
                times_of_day=["08:00"],
                start_date="2026-02-01",
                end_date="2026-01-01",
            )
        with self.assertRaises(ValueError):
            schedules.create_schedule(
                patient_id=999,
                medication_id=med_id,
                times_of_day=["08:00"],
                start_date="2026-01-01",
            )

    def test_foreign_keys_are_enforced(self):
        repo = MedicationRepository(self.db)
        with self.assertRaises(ValueError):
            repo.add_identifier(12345, "barcode", "111")
        with self.assertRaises(sqlite3.IntegrityError):
            with self.db.connect() as conn:
                conn.execute(
                    "INSERT INTO medication_identifiers "
                    "(medication_id, identifier_type, value, normalized_value, created_at) "
                    "VALUES (999, 'barcode', 'x', 'X', 'now')"
                )


class AnalysisAndIntakeRepositoryTests(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.patients = PatientRepository(self.db)
        self.meds = MedicationRepository(self.db)
        self.analyses = AnalysisRepository(self.db)
        self.intakes = IntakeRepository(self.db)
        self.alerts = AlertRepository(self.db)
        self.patient_id = self.patients.create_patient("Ayşe Yılmaz")
        self.med_id = self.meds.create(
            name="Ağrıkes 500 mg Tablet",
            active_ingredient="Parasetamol",
            dosage_strength="500 mg",
            identifiers=[("barcode", "8690000000001")],
        )

    def test_analysis_event_round_trip(self):
        catalog = self.meds.catalog()
        result = MedicationAnalyzer().analyze(
            AnalysisRequest(
                ocr_text="Ağrıkes 500 mg Tablet", expected_medication_id=self.med_id
            ),
            catalog,
        )
        event_id = self.analyses.save_result(result, patient_id=self.patient_id)
        event = self.analyses.get(event_id)
        self.assertEqual(event["decision"], "match")
        self.assertEqual(event["approval_allowed"], 1)
        self.assertEqual(event["detected_medication_id"], self.med_id)
        self.assertEqual(event["matches_expected"], 1)
        self.assertEqual(event["reasons"], list(result.reasons))
        self.assertEqual(len(event["top_candidates"]), len(result.candidates))
        self.assertEqual(event["raw_result"]["decision"], "match")

        with self.assertRaises(ValueError):
            self.analyses.save_result(result, patient_id=999)

    def test_alert_creation_and_validation(self):
        alert_id = self.alerts.create(
            patient_id=self.patient_id,
            alert_type="wrong_medication",
            message_tr="Yanlış ilaç uyarısı",
        )
        alert = self.alerts.get(alert_id)
        self.assertEqual(alert["status"], "pending")
        self.assertEqual(alert["alert_type"], "wrong_medication")
        with self.assertRaises(ValueError):
            self.alerts.create(
                patient_id=self.patient_id,
                alert_type="not_a_type",
                message_tr="x",
            )
        with self.assertRaises(ValueError):
            self.alerts.create(
                patient_id=999,
                alert_type="wrong_medication",
                message_tr="x",
            )

    def test_intake_logs_and_adherence_summary(self):
        self.intakes.create(
            patient_id=self.patient_id,
            medication_id=self.med_id,
            status="taken",
            scheduled_for="2026-01-02T08:00:00Z",
            confirmed_by_user=True,
        )
        self.intakes.create(
            patient_id=self.patient_id,
            medication_id=self.med_id,
            status="skipped",
            scheduled_for="2026-01-02T20:00:00Z",
            confirmed_by_user=False,
        )
        self.intakes.create(
            patient_id=self.patient_id,
            medication_id=self.med_id,
            status="pending",
            scheduled_for="2026-01-03T08:00:00Z",
        )
        summary = self.intakes.adherence_summary(
            self.patient_id, start_date="2026-01-02", end_date="2026-01-03"
        )
        self.assertEqual(summary["total_logs"], 3)
        self.assertEqual(summary["by_status"]["taken"], 1)
        self.assertEqual(summary["by_status"]["skipped"], 1)
        self.assertEqual(summary["by_status"]["pending"], 1)
        self.assertEqual(summary["adherence_rate"], 0.5)

        filtered = self.intakes.adherence_summary(
            self.patient_id, start_date="2026-01-02", end_date="2026-01-02"
        )
        self.assertEqual(filtered["total_logs"], 2)

        with self.assertRaises(ValueError):
            self.intakes.create(
                patient_id=self.patient_id, status="invalid"
            )
        with self.assertRaises(ValueError):
            self.intakes.create(patient_id=999, status="taken")


class IdentifierLookupTests(DatabaseTestCase):
    def test_find_by_alias_uses_text_normalization(self):
        repo = MedicationRepository(self.db)
        med_id = repo.create(
            name="Ağrıkes 500 mg Tablet",
            identifiers=[("name_alias", "Parasetamol 500 mg")],
        )
        found = repo.find_by_identifier(
            "PARASETAMOL  500MG", ("name_alias",)
        )
        self.assertEqual(found["id"], med_id)
        self.assertIsNone(repo.find_by_identifier("Parasetamol", ("name_alias",)))

    def test_find_by_identifier_respects_requested_types(self):
        repo = MedicationRepository(self.db)
        med_id = repo.create(
            name="Ağrıkes 500 mg Tablet",
            identifiers=[("barcode", "8690000000001"), ("name_alias", "Parol")],
        )
        self.assertEqual(
            repo.find_by_identifier("parol", ("barcode", "name_alias"))["id"], med_id
        )
        self.assertIsNone(repo.find_by_identifier("parol"))
        self.assertIsNone(repo.find_by_identifier("   "))


class MemoryDatabaseTests(unittest.TestCase):
    def test_in_memory_database_keeps_data_between_calls(self):
        db = Database(":memory:")
        db.initialize()
        self.assertTrue(db.is_initialized())
        med_id = MedicationRepository(db).create(
            name="Ağrıkes 500 mg Tablet",
            identifiers=[("barcode", "8690000000001")],
        )
        medications = MedicationRepository(db)
        self.assertEqual(medications.get(med_id)["name"], "Ağrıkes 500 mg Tablet")
        self.assertEqual(medications.find_by_barcode("8690000000001")["id"], med_id)


class CorruptDatabaseTests(unittest.TestCase):
    def test_corrupt_file_raises_and_releases_connection(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "broken.db"
            path.write_bytes(b"this is not a sqlite database" * 100)
            db = Database(path)
            with self.assertRaises(sqlite3.DatabaseError):
                db.is_initialized()
            path.write_bytes(b"")
            self.assertFalse(Database(path).is_initialized())


if __name__ == "__main__":
    unittest.main()
