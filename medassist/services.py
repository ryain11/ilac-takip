"""Application services connecting the analyzer to the SQLite database."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from typing import Any

from .analyzer.engine import MedicationAnalyzer
from .analyzer.models import AnalysisRequest, AnalysisResult, Decision
from .db.database import Database
from .db.repository import (
    AlertRepository,
    AnalysisRepository,
    IntakeRepository,
    MedicationRepository,
    PatientRepository,
    ScheduleRepository,
    validate_scheduled_for,
)

MISSED_DOSE_GRACE = timedelta(hours=1)


def _schedule_covers(schedule: dict[str, Any], day: str) -> bool:
    if not schedule["is_active"]:
        return False
    if day < schedule["start_date"]:
        return False
    if schedule["end_date"] is not None and day > schedule["end_date"]:
        return False
    days = schedule["days_of_week"]
    return days is None or date.fromisoformat(day).isoweekday() in days


@dataclass(frozen=True)
class AnalysisRecord:
    result: AnalysisResult
    event_id: int | None = None
    alert_id: int | None = None


class AnalysisService:
    def __init__(self, db: Database, analyzer: MedicationAnalyzer | None = None) -> None:
        self.db = db
        self.analyzer = analyzer or MedicationAnalyzer()
        self.medications = MedicationRepository(db)
        self.patients = PatientRepository(db)
        self.analyses = AnalysisRepository(db)
        self.alerts = AlertRepository(db)

    def analyze(
        self,
        request: AnalysisRequest,
        *,
        patient_id: int | None = None,
        record: bool = True,
        image_ref: str | None = None,
    ) -> AnalysisRecord:
        if patient_id is not None and self.patients.get_patient(patient_id) is None:
            raise ValueError(f"Patient {patient_id} does not exist")

        catalog = self.medications.catalog()
        by_id = {medication.id: medication for medication in catalog}
        result = self.analyzer.analyze(request, catalog)
        if image_ref is not None:
            result = replace(result, image_ref=image_ref)

        if not record:
            return AnalysisRecord(result=result)

        event_id = self.analyses.save_result(result, patient_id=patient_id)
        alert_id: int | None = None
        if (
            patient_id is not None
            and result.decision == Decision.MISMATCH
            and not (
                result.best_candidate is not None
                and result.best_candidate.medication_id in request.also_due_medication_ids
            )
        ):
            expected = (
                by_id.get(result.expected_medication_id)
                if result.expected_medication_id is not None
                else None
            )
            detected = result.best_candidate
            parts = ["Yanlış ilaç uyarısı:"]
            if expected is not None:
                parts.append(f"Beklenen ilaç '{expected.name}'.")
            if detected is not None:
                parts.append(f"Algılanan ilaç '{detected.name}'.")
            alert_id = self.alerts.create(
                patient_id=patient_id,
                alert_type="wrong_medication",
                message_tr=" ".join(parts),
                analysis_event_id=event_id,
            )
        return AnalysisRecord(result=result, event_id=event_id, alert_id=alert_id)


class IntakeService:
    def __init__(self, db: Database) -> None:
        self.db = db
        self.intakes = IntakeRepository(db)
        self.analyses = AnalysisRepository(db)
        self.schedules = ScheduleRepository(db)
        self.patients = PatientRepository(db)

    def record_intake(
        self,
        patient_id: int,
        *,
        status: str = "taken",
        medication_id: int | None = None,
        schedule_id: int | None = None,
        analysis_event_id: int | None = None,
        scheduled_for: str | date | None = None,
        confirmed_by_user: bool = True,
        notes: str | None = None,
    ) -> int:
        if self.patients.get_patient(patient_id) is None:
            raise ValueError(f"Patient {patient_id} does not exist")
        if status == "taken" and not confirmed_by_user:
            raise ValueError("A 'taken' intake must be confirmed by the user")
        scheduled_for = validate_scheduled_for(scheduled_for)

        if analysis_event_id is not None:
            event = self.analyses.get(analysis_event_id)
            if event is None:
                raise ValueError(f"Analysis event {analysis_event_id} does not exist")
            if event["patient_id"] is not None and event["patient_id"] != patient_id:
                raise ValueError("Analysis event belongs to another patient")
            if event["decision"] != Decision.MATCH.value or not event["approval_allowed"]:
                raise ValueError(
                    "Intake confirmation requires an approved match analysis; "
                    f"event {analysis_event_id} has decision '{event['decision']}'"
                )
            if status != "taken":
                raise ValueError("Only a taken intake can be linked to an analysis")
            if medication_id is not None and event["detected_medication_id"] != medication_id:
                raise ValueError(
                    "medication_id does not match the medication detected by the analysis"
                )
            medication_id = event["detected_medication_id"]

        if status == "taken" and scheduled_for is None:
            raise ValueError("A 'taken' intake needs scheduled_for")

        if schedule_id is not None:
            schedule = self.schedules.get_schedule(schedule_id)
            if schedule is None:
                raise ValueError(f"Schedule {schedule_id} does not exist")
            if schedule["patient_id"] != patient_id:
                raise ValueError("Schedule belongs to another patient")
            if medication_id is not None and schedule["medication_id"] != medication_id:
                raise ValueError("medication_id does not match the schedule")
            if medication_id is None:
                medication_id = schedule["medication_id"]
            if status == "taken" and not _schedule_covers(schedule, scheduled_for[:10]):
                raise ValueError(f"Medication is not scheduled on {scheduled_for[:10]}")

        if status == "taken" and schedule_id is None:
            if medication_id is None:
                raise ValueError("A 'taken' intake needs a medication or a schedule")
            day = scheduled_for[:10]
            schedules = self.schedules.list_for_patient(patient_id, active_only=True)
            if not any(
                schedule["medication_id"] == medication_id
                and _schedule_covers(schedule, day)
                for schedule in schedules
            ):
                raise ValueError(f"Medication is not scheduled on {day}")

        return self.intakes.create(
            patient_id=patient_id,
            status=status,
            medication_id=medication_id,
            schedule_id=schedule_id,
            analysis_event_id=analysis_event_id,
            scheduled_for=scheduled_for,
            confirmed_by_user=confirmed_by_user,
            notes=notes,
        )

    def adherence_summary(
        self,
        patient_id: int,
        *,
        start_date: str | date | None = None,
        end_date: str | date | None = None,
    ) -> dict[str, Any]:
        if self.patients.get_patient(patient_id) is None:
            raise ValueError(f"Patient {patient_id} does not exist")
        self._record_missed_doses(patient_id)
        return self.intakes.adherence_summary(
            patient_id, start_date=start_date, end_date=end_date
        )

    def _record_missed_doses(self, patient_id: int) -> int:
        now = datetime.now().astimezone()
        today = now.date()
        doses: list[tuple[int | None, int | None, str]] = []
        for schedule in self.schedules.list_for_patient(patient_id, active_only=True):
            day = date.fromisoformat(schedule["start_date"])
            last = today
            if schedule["end_date"] is not None:
                last = min(today, date.fromisoformat(schedule["end_date"]))
            while day <= last:
                if _schedule_covers(schedule, day.isoformat()):
                    for time_text in schedule["times_of_day"]:
                        slot = datetime.combine(
                            day, time.fromisoformat(time_text)
                        ).astimezone()
                        if slot + MISSED_DOSE_GRACE <= now:
                            doses.append(
                                (
                                    schedule["medication_id"],
                                    schedule["id"],
                                    slot.isoformat(),
                                )
                            )
                day += timedelta(days=1)
        return self.intakes.record_missed(patient_id, doses)
