import tempfile
import unittest
from pathlib import Path

from medassist.analyzer.models import AnalysisRequest, Decision
from medassist.db.database import Database
from medassist.db.repository import (
    AlertRepository,
    AnalysisRepository,
    IntakeRepository,
    MedicationRepository,
    PatientRepository,
    ScheduleRepository,
)
from medassist.seed import seed_sample_data
from medassist.services import AnalysisService, IntakeService


class ServiceTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "test.db", synchronous="OFF")
        self.db.initialize()
        self.seed_result = seed_sample_data(self.db)
        self.patients = PatientRepository(self.db)
        self.medications = MedicationRepository(self.db)
        self.analyses = AnalysisRepository(self.db)
        self.intakes = IntakeRepository(self.db)
        self.schedules = ScheduleRepository(self.db)
        self.alerts = AlertRepository(self.db)
        self.patient_id = self.patients.list_patients()[0]["id"]

    def tearDown(self):
        self._tmp.cleanup()


class SeedTests(ServiceTestCase):
    def test_seed_inserts_sample_records_and_is_idempotent(self):
        self.assertFalse(self.seed_result["skipped"])
        self.assertEqual(self.seed_result["medications"], 4)
        self.assertEqual(self.seed_result["patients"], 1)
        self.assertEqual(self.seed_result["caregivers"], 1)
        self.assertEqual(self.seed_result["schedules"], 4)

        second = seed_sample_data(self.db)
        self.assertTrue(second["skipped"])
        self.assertEqual(second["medications"], 0)

        meds = {med["name"]: med for med in self.medications.list_all()}
        agrikes = meds["Ağrıkes 500 mg Tablet"]
        self.assertEqual(
            self.medications.find_by_barcode("8690000000001")["id"], agrikes["id"]
        )
        caregivers = self.patients.list_caregivers_for_patient(self.patient_id)
        self.assertEqual(caregivers[0]["full_name"], "Mehmet Yılmaz")
        self.assertEqual(
            len(self.schedules.list_for_patient(self.patient_id)), 4
        )


class AnalysisServiceTests(ServiceTestCase):
    def test_match_is_recorded_without_alert(self):
        service = AnalysisService(self.db)
        meds = {med["name"]: med for med in self.medications.list_all()}
        agrikes_id = meds["Ağrıkes 500 mg Tablet"]["id"]

        record = service.analyze(
            AnalysisRequest(
                ocr_text="Ağrıkes 500 mg Tablet",
                expected_medication_id=agrikes_id,
            ),
            patient_id=self.patient_id,
        )
        self.assertEqual(record.result.decision, Decision.MATCH)
        self.assertIsNotNone(record.event_id)
        self.assertIsNone(record.alert_id)
        event = self.analyses.get(record.event_id)
        self.assertEqual(event["decision"], "match")
        self.assertEqual(event["approval_allowed"], 1)
        self.assertEqual(event["detected_medication_id"], agrikes_id)
        self.assertEqual(self.alerts.list(patient_id=self.patient_id), [])

    def test_mismatch_creates_turkish_wrong_medication_alert(self):
        service = AnalysisService(self.db)
        meds = {med["name"]: med for med in self.medications.list_all()}
        agrikes_id = meds["Ağrıkes 500 mg Tablet"]["id"]
        seker_id = meds["ŞekerDenge 10 mg Tablet"]["id"]

        record = service.analyze(
            AnalysisRequest(
                ocr_text="ŞekerDenge 10 mg Tablet",
                expected_medication_id=agrikes_id,
            ),
            patient_id=self.patient_id,
        )
        self.assertEqual(record.result.decision, Decision.MISMATCH)
        self.assertIsNotNone(record.alert_id)
        event = self.analyses.get(record.event_id)
        self.assertEqual(event["decision"], "mismatch")
        self.assertEqual(event["approval_allowed"], 0)
        self.assertEqual(event["detected_medication_id"], seker_id)

        alerts = self.alerts.list(patient_id=self.patient_id)
        self.assertEqual(len(alerts), 1)
        alert = alerts[0]
        self.assertEqual(alert["alert_type"], "wrong_medication")
        self.assertEqual(alert["status"], "pending")
        self.assertEqual(alert["analysis_event_id"], record.event_id)
        self.assertIn("Yanlış ilaç uyarısı", alert["message_tr"])
        self.assertIn("Ağrıkes 500 mg Tablet", alert["message_tr"])
        self.assertIn("ŞekerDenge 10 mg Tablet", alert["message_tr"])

    def test_also_due_medication_creates_no_alert(self):
        service = AnalysisService(self.db)
        meds = {med["name"]: med for med in self.medications.list_all()}
        agrikes_id = meds["Ağrıkes 500 mg Tablet"]["id"]
        seker_id = meds["ŞekerDenge 10 mg Tablet"]["id"]

        record = service.analyze(
            AnalysisRequest(
                ocr_text="ŞekerDenge 10 mg Tablet",
                expected_medication_id=agrikes_id,
                also_due_medication_ids=(seker_id,),
            ),
            patient_id=self.patient_id,
        )
        self.assertNotEqual(record.result.decision, Decision.MISMATCH)
        self.assertIn("also_due_medication", record.result.reasons)
        self.assertIsNone(record.alert_id)
        self.assertEqual(self.alerts.list(patient_id=self.patient_id), [])

    def test_uncertain_does_not_create_family_alert(self):
        service = AnalysisService(self.db)
        meds = {med["name"]: med for med in self.medications.list_all()}
        agrikes_id = meds["Ağrıkes 500 mg Tablet"]["id"]
        record = service.analyze(
            AnalysisRequest(
                ocr_text="Ağrıkes 500 mg Tablet",
                ocr_confidence=0.3,
                expected_medication_id=agrikes_id,
            ),
            patient_id=self.patient_id,
        )
        self.assertEqual(record.result.decision, Decision.UNCERTAIN)
        self.assertFalse(record.result.approval_allowed)
        self.assertIsNone(record.alert_id)
        self.assertEqual(self.alerts.list(patient_id=self.patient_id), [])

    def test_no_record_skips_database_write(self):
        service = AnalysisService(self.db)
        record = service.analyze(
            AnalysisRequest(ocr_text="Ağrıkes 500 mg Tablet"), record=False
        )
        self.assertIsNone(record.event_id)
        self.assertEqual(self.analyses.list_recent(), [])

    def test_unknown_patient_is_rejected(self):
        service = AnalysisService(self.db)
        with self.assertRaises(ValueError):
            service.analyze(
                AnalysisRequest(ocr_text="Ağrıkes 500 mg Tablet"),
                patient_id=9999,
            )


class IntakeServiceTests(ServiceTestCase):
    def _approved_event(self):
        service = AnalysisService(self.db)
        meds = {med["name"]: med for med in self.medications.list_all()}
        agrikes_id = meds["Ağrıkes 500 mg Tablet"]["id"]
        record = service.analyze(
            AnalysisRequest(
                ocr_text="Ağrıkes 500 mg Tablet",
                expected_medication_id=agrikes_id,
            ),
            patient_id=self.patient_id,
        )
        return agrikes_id, record

    def test_confirm_intake_from_approved_match(self):
        med_id, record = self._approved_event()
        service = IntakeService(self.db)
        intake_id = service.record_intake(
            self.patient_id,
            analysis_event_id=record.event_id,
            scheduled_for="2026-01-02T08:00:00Z",
        )
        intake = self.intakes.get(intake_id)
        self.assertEqual(intake["status"], "taken")
        self.assertEqual(intake["confirmed_by_user"], 1)
        self.assertIsNotNone(intake["confirmed_at"])
        self.assertEqual(intake["medication_id"], med_id)
        self.assertEqual(intake["analysis_event_id"], record.event_id)

        summary = service.adherence_summary(self.patient_id)
        self.assertEqual(summary["by_status"]["taken"], 1)
        self.assertEqual(summary["adherence_rate"], 1.0)

    def test_non_approved_event_cannot_be_confirmed(self):
        service = IntakeService(self.db)
        analysis_service = AnalysisService(self.db)
        unknown = analysis_service.analyze(
            AnalysisRequest(ocr_text="zzzz yyyy"), patient_id=self.patient_id
        )
        with self.assertRaises(ValueError):
            service.record_intake(
                self.patient_id, analysis_event_id=unknown.event_id
            )

    def test_wrong_medication_event_cannot_be_confirmed(self):
        analysis_service = AnalysisService(self.db)
        meds = {med["name"]: med for med in self.medications.list_all()}
        record = analysis_service.analyze(
            AnalysisRequest(
                ocr_text="ŞekerDenge 10 mg Tablet",
                expected_medication_id=meds["Ağrıkes 500 mg Tablet"]["id"],
            ),
            patient_id=self.patient_id,
        )
        self.assertEqual(record.result.decision, Decision.MISMATCH)
        with self.assertRaises(ValueError):
            IntakeService(self.db).record_intake(
                self.patient_id, analysis_event_id=record.event_id
            )

    def test_taken_requires_user_confirmation(self):
        service = IntakeService(self.db)
        with self.assertRaises(ValueError):
            service.record_intake(
                self.patient_id, status="taken", confirmed_by_user=False
            )

    def test_manual_skipped_intake_is_allowed(self):
        service = IntakeService(self.db)
        meds = {med["name"]: med for med in self.medications.list_all()}
        intake_id = service.record_intake(
            self.patient_id,
            status="skipped",
            medication_id=meds["Ağrıkes 500 mg Tablet"]["id"],
            confirmed_by_user=False,
            notes="Örnek atlama kaydı",
        )
        self.assertEqual(self.intakes.get(intake_id)["status"], "skipped")

    def test_schedule_id_is_persisted(self):
        schedule_id = self.schedules.list_for_patient(self.patient_id)[0]["id"]
        meds = {med["name"]: med for med in self.medications.list_all()}
        service = IntakeService(self.db)
        intake_id = service.record_intake(
            self.patient_id,
            schedule_id=schedule_id,
            medication_id=meds["Ağrıkes 500 mg Tablet"]["id"],
            scheduled_for="2026-01-02T08:00:00Z",
        )
        self.assertEqual(self.intakes.get(intake_id)["schedule_id"], schedule_id)

    def test_schedule_for_another_medication_is_rejected(self):
        schedule_id = self.schedules.list_for_patient(self.patient_id)[0]["id"]
        meds = {med["name"]: med for med in self.medications.list_all()}
        with self.assertRaises(ValueError):
            IntakeService(self.db).record_intake(
                self.patient_id,
                schedule_id=schedule_id,
                medication_id=meds["ŞekerDenge 10 mg Tablet"]["id"],
            )


if __name__ == "__main__":
    unittest.main()
