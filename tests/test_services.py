import tempfile
import unittest
from datetime import date, datetime, time
from pathlib import Path

from medassist.analyzer.models import AnalysisRequest, Decision
from medassist.db.database import Database
from medassist.db.repository import (
    AlertRepository,
    AnalysisAlreadyUsedError,
    AnalysisRepository,
    DuplicateDoseError,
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

        summary = service.adherence_summary(
            self.patient_id, start_date="2026-01-02", end_date="2026-01-02"
        )
        self.assertEqual(summary["by_status"]["taken"], 1)
        self.assertGreater(summary["by_status"]["missed"], 0)
        self.assertLess(summary["adherence_rate"], 1.0)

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


def _local(day: str, hhmm: str) -> str:
    return datetime.combine(date.fromisoformat(day), time.fromisoformat(hhmm)).astimezone().isoformat()


class IntakeRuleTests(ServiceTestCase):
    def setUp(self):
        super().setUp()
        self.service = IntakeService(self.db)
        self.agrikes_id = {m["name"]: m["id"] for m in self.medications.list_all()}[
            "Ağrıkes 500 mg Tablet"
        ]
        self.patient = self.patients.create_patient("Kural Testi")
        self.schedule_id = self.schedules.create_schedule(
            patient_id=self.patient,
            medication_id=self.agrikes_id,
            times_of_day=["08:00"],
            start_date="2026-01-01",
            end_date="2026-01-07",
            days_of_week=[1, 2, 3, 4, 5],
        )

    def test_same_dose_cannot_be_taken_twice(self):
        self.service.record_intake(
            self.patient, medication_id=self.agrikes_id, scheduled_for="2026-01-02T08:00:00Z"
        )
        with self.assertRaises(DuplicateDoseError) as ctx:
            self.service.record_intake(
                self.patient,
                schedule_id=self.schedule_id,
                scheduled_for="2026-01-02T08:00:00+00:00",
            )
        self.assertEqual(ctx.exception.code, "duplicate_dose")
        self.service.record_intake(
            self.patient, medication_id=self.agrikes_id, scheduled_for="2026-01-02T20:00:00Z"
        )

    def test_one_analysis_confirms_only_one_dose(self):
        record = AnalysisService(self.db).analyze(
            AnalysisRequest(
                ocr_text="Ağrıkes 500 mg Tablet", expected_medication_id=self.agrikes_id
            ),
            patient_id=self.patient,
        )
        self.service.record_intake(
            self.patient, analysis_event_id=record.event_id, scheduled_for="2026-01-02T08:00:00Z"
        )
        with self.assertRaises(AnalysisAlreadyUsedError) as ctx:
            self.service.record_intake(
                self.patient,
                analysis_event_id=record.event_id,
                scheduled_for="2026-01-02T20:00:00Z",
            )
        self.assertEqual(ctx.exception.code, "analysis_already_used")

    def test_taken_needs_schedule_on_that_day(self):
        for scheduled_for in (
            "2026-01-03T08:00:00Z",
            "2025-12-31T08:00:00Z",
            "2026-01-08T08:00:00Z",
        ):
            with self.subTest(scheduled_for=scheduled_for), self.assertRaises(ValueError):
                self.service.record_intake(
                    self.patient, schedule_id=self.schedule_id, scheduled_for=scheduled_for
                )
            with self.subTest(scheduled_for=scheduled_for), self.assertRaises(ValueError):
                self.service.record_intake(
                    self.patient, medication_id=self.agrikes_id, scheduled_for=scheduled_for
                )
        self.service.record_intake(
            self.patient, medication_id=self.agrikes_id, scheduled_for="2026-01-01T08:00:00Z"
        )
        self.service.record_intake(
            self.patient, medication_id=self.agrikes_id, scheduled_for="2026-01-05T08:00:00Z"
        )

    def test_taken_needs_scheduled_for_and_medication(self):
        with self.assertRaises(ValueError):
            self.service.record_intake(self.patient, medication_id=self.agrikes_id)
        with self.assertRaises(ValueError):
            self.service.record_intake(
                self.patient, scheduled_for="2026-01-02T08:00:00Z"
            )

    def test_missed_doses_are_recorded_and_lower_adherence(self):
        self.service.record_intake(
            self.patient, medication_id=self.agrikes_id, scheduled_for=_local("2026-01-01", "08:00")
        )
        summary = self.service.adherence_summary(
            self.patient, start_date="2026-01-01", end_date="2026-01-07"
        )
        self.assertEqual(summary["by_status"]["taken"], 1)
        self.assertEqual(summary["by_status"]["missed"], 4)
        self.assertEqual(summary["adherence_rate"], 0.2)

        again = self.service.adherence_summary(
            self.patient, start_date="2026-01-01", end_date="2026-01-07"
        )
        self.assertEqual(again["total_logs"], 5)

    def test_late_taken_replaces_missed_log(self):
        self.service.adherence_summary(
            self.patient, start_date="2026-01-02", end_date="2026-01-02"
        )
        self.service.record_intake(
            self.patient,
            medication_id=self.agrikes_id,
            schedule_id=self.schedule_id,
            scheduled_for=_local("2026-01-02", "08:00"),
        )
        summary = self.service.adherence_summary(
            self.patient, start_date="2026-01-02", end_date="2026-01-02"
        )
        self.assertEqual(summary["total_logs"], 1)
        self.assertEqual(summary["by_status"]["taken"], 1)
        self.assertEqual(summary["by_status"]["missed"], 0)

    def test_night_dose_after_midnight_stays_on_its_day(self):
        self.intakes.create(
            patient_id=self.patient,
            medication_id=self.agrikes_id,
            status="skipped",
            scheduled_for="2026-01-03T00:30:00+03:00",
        )
        day = self.intakes.adherence_summary(
            self.patient, start_date="2026-01-03", end_date="2026-01-03"
        )
        previous = self.intakes.adherence_summary(
            self.patient, start_date="2026-01-02", end_date="2026-01-02"
        )
        self.assertEqual(day["total_logs"], 1)
        self.assertEqual(previous["total_logs"], 0)

    def test_invalid_dates_and_empty_lists_are_rejected(self):
        for scheduled_for in ("2026-02-30T08:00:00Z", "not a date", "", "2026-01-02T25:00"):
            with self.subTest(scheduled_for=scheduled_for), self.assertRaises(ValueError):
                self.service.record_intake(
                    self.patient, status="pending", scheduled_for=scheduled_for
                )
        with self.assertRaises(ValueError):
            self.service.adherence_summary(self.patient, start_date="2026-02-30")
        for kwargs in (
            {"times_of_day": []},
            {"days_of_week": []},
            {"start_date": "2026-13-01"},
            {"start_date": None},
            {"start_date": "2026-01-01", "end_date": "2026-02-30"},
        ):
            params = {
                "patient_id": self.patient,
                "medication_id": self.agrikes_id,
                "times_of_day": ["08:00"],
                "start_date": "2026-01-01",
            }
            params.update(kwargs)
            with self.subTest(**kwargs), self.assertRaises(ValueError):
                self.schedules.create_schedule(**params)


if __name__ == "__main__":
    unittest.main()
