"""Seed the database with clearly synthetic sample records."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .db.database import Database
from .db.repository import (
    MedicationRepository,
    PatientRepository,
    ScheduleRepository,
)

SAMPLE_DATA_PATH = Path(__file__).with_name("data") / "sample_data.json"


def load_sample_data(path: str | Path | None = None) -> dict[str, Any]:
    data_path = Path(path) if path is not None else SAMPLE_DATA_PATH
    return json.loads(data_path.read_text(encoding="utf-8"))


def seed_sample_data(
    db: Database, *, data_path: str | Path | None = None
) -> dict[str, int | bool]:
    """Insert sample medications, patient, caregiver and schedules.

    Idempotent: if any medication or patient already exists, nothing is
    inserted and ``{"skipped": True, ...}`` is returned.
    """
    db.initialize()
    medications = MedicationRepository(db)
    patients = PatientRepository(db)
    schedules = ScheduleRepository(db)

    if medications.list_all(active_only=False) or patients.list_patients():
        return {
            "skipped": True,
            "medications": 0,
            "patients": 0,
            "caregivers": 0,
            "schedules": 0,
        }

    data = load_sample_data(data_path)
    medication_ids: dict[str, int] = {}
    patient_ids: dict[str, int] = {}
    caregiver_ids: dict[str, int] = {}

    for item in data.get("medications", []):
        identifiers = [
            (identifier["type"], identifier["value"])
            for identifier in item.get("identifiers", [])
        ]
        medication_ids[item["key"]] = medications.create(
            name=item["name"],
            active_ingredient=item.get("active_ingredient", ""),
            dosage_strength=item.get("dosage_strength", ""),
            pharmaceutical_form=item.get("pharmaceutical_form", ""),
            manufacturer=item.get("manufacturer", ""),
            usage_instructions_tr=item.get("usage_instructions_tr", ""),
            identifiers=identifiers,
        )

    for item in data.get("patients", []):
        patient_ids[item["key"]] = patients.create_patient(
            item["full_name"],
            birth_date=item.get("birth_date"),
            notes=item.get("notes"),
        )

    for item in data.get("caregivers", []):
        caregiver_ids[item["key"]] = patients.create_caregiver(
            item["full_name"],
            phone=item.get("phone"),
            email=item.get("email"),
        )

    for link in data.get("links", []):
        patients.link_caregiver(
            patient_ids[link["patient_key"]],
            caregiver_ids[link["caregiver_key"]],
            link.get("relationship", ""),
        )

    for item in data.get("schedules", []):
        schedules.create_schedule(
            patient_id=patient_ids[item["patient_key"]],
            medication_id=medication_ids[item["medication_key"]],
            dose_amount=item.get("dose_amount", "1 doz"),
            times_of_day=item.get("times_of_day", []),
            days_of_week=item.get("days_of_week"),
            start_date=item["start_date"],
            end_date=item.get("end_date"),
        )

    return {
        "skipped": False,
        "medications": len(medication_ids),
        "patients": len(patient_ids),
        "caregivers": len(caregiver_ids),
        "schedules": len(data.get("schedules", [])),
    }
