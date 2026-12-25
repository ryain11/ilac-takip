"""SQLite repositories for medications, patients, schedules, analyses and intakes."""

from __future__ import annotations

from datetime import date, datetime, timezone
import hashlib
import json
import re
import secrets
import sqlite3
from typing import Any, Sequence

from ..analyzer.models import AnalysisResult
from ..analyzer.normalizer import normalize_identifier, normalize_text
from ..models import MedicationSnapshot
from .database import Database, utc_now_iso

IDENTIFIER_TYPES = ("barcode", "qr_code", "name_alias")
ALERT_TYPES = ("wrong_medication", "uncertain_recognition", "missed_dose")
INTAKE_STATUSES = ("taken", "skipped", "missed", "pending")
DECISIONS = ("match", "mismatch", "uncertain", "unknown")


class DuplicateDoseError(ValueError):
    code = "duplicate_dose"


class AnalysisAlreadyUsedError(ValueError):
    code = "analysis_already_used"


def _iso_date(value: str | date | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return str(value)


def _valid_date(value: str | date | None, field_name: str) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        raise ValueError(f"{field_name} must be a date (YYYY-MM-DD)")
    if isinstance(value, date):
        return value.isoformat()
    try:
        return date.fromisoformat(str(value)).isoformat()
    except ValueError as exc:
        raise ValueError(f"{field_name} must be a date (YYYY-MM-DD)") from exc


def validate_scheduled_for(value: str | date | datetime | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    text = str(value)
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        pass
    try:
        datetime.fromisoformat(
            text[:-1] + "+00:00" if text[-1:] in ("Z", "z") else text
        )
    except ValueError as exc:
        raise ValueError("scheduled_for must be an ISO date or datetime") from exc
    return text


def _dose_key(scheduled_for: str) -> str:
    """Return the instant a dose is scheduled for, so equal instants compare equal."""
    if len(scheduled_for) == 10:
        return scheduled_for
    try:
        parsed = datetime.fromisoformat(
            scheduled_for[:-1] + "+00:00"
            if scheduled_for[-1:] in ("Z", "z")
            else scheduled_for
        )
    except ValueError:
        return scheduled_for
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed.isoformat()


def _require_text(value: str, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string")
    return value.strip()


class MedicationRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    @staticmethod
    def _identifier_normalized(identifier_type: str, value: str) -> str:
        if identifier_type in {"barcode", "qr_code"}:
            return normalize_identifier(value)
        return normalize_text(value)

    def create(
        self,
        *,
        name: str,
        active_ingredient: str = "",
        dosage_strength: str = "",
        pharmaceutical_form: str = "",
        manufacturer: str = "",
        usage_instructions_tr: str = "",
        identifiers: Sequence[tuple[str, str]] = (),
    ) -> int:
        name = _require_text(name, "name")
        normalized_name = normalize_text(name)
        now = utc_now_iso()
        with self.db.connect() as conn:
            try:
                cursor = conn.execute(
                    """
                    INSERT INTO medications (
                        name, normalized_name, active_ingredient, dosage_strength,
                        pharmaceutical_form, manufacturer, usage_instructions_tr,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        name,
                        normalized_name,
                        active_ingredient or "",
                        dosage_strength or "",
                        pharmaceutical_form or "",
                        manufacturer or "",
                        usage_instructions_tr or "",
                        now,
                        now,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError(f"Medication already exists: {name}") from exc
            medication_id = int(cursor.lastrowid)
            for identifier_type, value in identifiers:
                self._insert_identifier(
                    conn, medication_id, identifier_type, value, now
                )
        return medication_id

    @staticmethod
    def _insert_identifier(
        conn: sqlite3.Connection,
        medication_id: int,
        identifier_type: str,
        value: str,
        now: str,
    ) -> int:
        if identifier_type not in IDENTIFIER_TYPES:
            raise ValueError(f"Unsupported identifier type: {identifier_type}")
        value = _require_text(value, "identifier value")
        normalized_value = MedicationRepository._identifier_normalized(
            identifier_type, value
        )
        if not normalized_value:
            raise ValueError("identifier value normalizes to empty")
        med = conn.execute(
            "SELECT id FROM medications WHERE id = ?", (medication_id,)
        ).fetchone()
        if med is None:
            raise ValueError(f"Medication {medication_id} does not exist")
        try:
            cursor = conn.execute(
                """
                INSERT INTO medication_identifiers (
                    medication_id, identifier_type, value, normalized_value, created_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (medication_id, identifier_type, value, normalized_value, now),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError(
                f"Identifier already registered: {identifier_type}={value}"
            ) from exc
        return int(cursor.lastrowid)

    def add_identifier(
        self, medication_id: int, identifier_type: str, value: str
    ) -> int:
        with self.db.connect() as conn:
            return self._insert_identifier(
                conn, medication_id, identifier_type, value, utc_now_iso()
            )

    def get(self, medication_id: int) -> dict[str, Any] | None:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM medications WHERE id = ?", (medication_id,)
            ).fetchone()
            if row is None:
                return None
            result = dict(row)
            identifiers = conn.execute(
                "SELECT * FROM medication_identifiers WHERE medication_id = ? "
                "ORDER BY id",
                (medication_id,),
            ).fetchall()
            result["identifiers"] = [dict(item) for item in identifiers]
            return result

    def list_all(self, *, active_only: bool = True) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            query = "SELECT * FROM medications"
            if active_only:
                query += " WHERE is_active = 1"
            query += " ORDER BY name"
            rows = conn.execute(query).fetchall()
            medications = [dict(row) for row in rows]
            for medication in medications:
                identifiers = conn.execute(
                    "SELECT * FROM medication_identifiers WHERE medication_id = ? "
                    "ORDER BY id",
                    (medication["id"],),
                ).fetchall()
                medication["identifiers"] = [dict(item) for item in identifiers]
            return medications

    def find_by_identifier(
        self,
        value: str,
        identifier_types: Sequence[str] = ("barcode", "qr_code"),
    ) -> dict[str, Any] | None:
        conditions: list[str] = []
        params: list[str] = []
        for identifier_type in identifier_types:
            normalized = self._identifier_normalized(identifier_type, value)
            if not normalized:
                continue
            conditions.append("(mi.identifier_type = ? AND mi.normalized_value = ?)")
            params.extend((identifier_type, normalized))
        if not conditions:
            return None
        with self.db.connect() as conn:
            row = conn.execute(
                f"""
                SELECT m.* FROM medications m
                JOIN medication_identifiers mi ON mi.medication_id = m.id
                WHERE ({" OR ".join(conditions)})
                  AND m.is_active = 1
                LIMIT 1
                """,
                params,
            ).fetchone()
            return dict(row) if row is not None else None

    def find_by_barcode(self, value: str) -> dict[str, Any] | None:
        return self.find_by_identifier(value, ("barcode", "qr_code"))

    def catalog(self, *, active_only: bool = True) -> list[MedicationSnapshot]:
        with self.db.connect() as conn:
            med_query = "SELECT * FROM medications"
            if active_only:
                med_query += " WHERE is_active = 1"
            med_query += " ORDER BY id"
            med_rows = conn.execute(med_query).fetchall()
            identifier_rows = conn.execute(
                "SELECT medication_id, identifier_type, value "
                "FROM medication_identifiers ORDER BY id"
            ).fetchall()

        grouped: dict[int, dict[str, list[str]]] = {}
        for row in identifier_rows:
            grouped.setdefault(row["medication_id"], {}).setdefault(
                row["identifier_type"], []
            ).append(row["value"])

        catalog: list[MedicationSnapshot] = []
        for row in med_rows:
            ids = grouped.get(row["id"], {})
            catalog.append(
                MedicationSnapshot(
                    id=int(row["id"]),
                    name=row["name"],
                    active_ingredient=row["active_ingredient"],
                    dosage_strength=row["dosage_strength"],
                    pharmaceutical_form=row["pharmaceutical_form"],
                    manufacturer=row["manufacturer"],
                    usage_instructions_tr=row["usage_instructions_tr"],
                    aliases=tuple(ids.get("name_alias", [])),
                    barcodes=tuple(ids.get("barcode", [])),
                    qr_codes=tuple(ids.get("qr_code", [])),
                )
            )
        return catalog


class PatientRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def create_patient(
        self,
        full_name: str,
        *,
        birth_date: str | date | None = None,
        notes: str | None = None,
    ) -> int:
        full_name = _require_text(full_name, "full_name")
        now = utc_now_iso()
        with self.db.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO patients (full_name, birth_date, notes, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (full_name, _iso_date(birth_date), notes, now, now),
            )
            return int(cursor.lastrowid)

    def get_patient(self, patient_id: int) -> dict[str, Any] | None:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM patients WHERE id = ?", (patient_id,)
            ).fetchone()
            return dict(row) if row is not None else None

    def list_patients(self) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            rows = conn.execute("SELECT * FROM patients ORDER BY id").fetchall()
            return [dict(row) for row in rows]

    def create_caregiver(
        self,
        full_name: str,
        *,
        phone: str | None = None,
        email: str | None = None,
    ) -> int:
        full_name = _require_text(full_name, "full_name")
        with self.db.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO caregivers (full_name, phone, email, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (full_name, phone, email, utc_now_iso()),
            )
            return int(cursor.lastrowid)

    def link_caregiver(
        self, patient_id: int, caregiver_id: int, relationship: str = ""
    ) -> None:
        with self.db.connect() as conn:
            patient = conn.execute(
                "SELECT id FROM patients WHERE id = ?", (patient_id,)
            ).fetchone()
            caregiver = conn.execute(
                "SELECT id FROM caregivers WHERE id = ?", (caregiver_id,)
            ).fetchone()
            if patient is None:
                raise ValueError(f"Patient {patient_id} does not exist")
            if caregiver is None:
                raise ValueError(f"Caregiver {caregiver_id} does not exist")
            conn.execute(
                """
                INSERT INTO caregiver_links (
                    patient_id, caregiver_id, relationship, is_active, created_at
                ) VALUES (?, ?, ?, 1, ?)
                ON CONFLICT(patient_id, caregiver_id) DO UPDATE SET
                    relationship = excluded.relationship,
                    is_active = 1
                """,
                (patient_id, caregiver_id, relationship, utc_now_iso()),
            )

    def list_caregivers_for_patient(self, patient_id: int) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            rows = conn.execute(
                """
                SELECT c.id, c.full_name, c.phone, c.email,
                       cl.relationship, cl.is_active
                FROM caregiver_links cl
                JOIN caregivers c ON c.id = cl.caregiver_id
                WHERE cl.patient_id = ? AND cl.is_active = 1
                ORDER BY c.id
                """,
                (patient_id,),
            ).fetchall()
            return [dict(row) for row in rows]


class ScheduleRepository:
    _TIME_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")

    def __init__(self, db: Database) -> None:
        self.db = db

    @classmethod
    def _validate_times(cls, times_of_day: Sequence[str]) -> list[str]:
        times = list(times_of_day)
        for item in times:
            if not isinstance(item, str) or not cls._TIME_RE.match(item):
                raise ValueError(f"Invalid time_of_day (expected HH:MM): {item!r}")
        return times

    def create_schedule(
        self,
        *,
        patient_id: int,
        medication_id: int,
        times_of_day: Sequence[str],
        start_date: str | date,
        end_date: str | date | None = None,
        dose_amount: str = "1 doz",
        days_of_week: Sequence[int] | None = None,
    ) -> int:
        times = self._validate_times(times_of_day)
        if not times:
            raise ValueError("times_of_day must contain at least one time")
        start = _valid_date(start_date, "start_date")
        if start is None:
            raise ValueError("start_date is required")
        end = _valid_date(end_date, "end_date")
        if end is not None and end < start:
            raise ValueError("end_date cannot be before start_date")
        if days_of_week is not None:
            days = list(days_of_week)
            if not days:
                raise ValueError("days_of_week must not be empty (omit it for every day)")
            if any(
                isinstance(day, bool) or not isinstance(day, int) or day < 1 or day > 7
                for day in days
            ):
                raise ValueError("days_of_week values must be integers from 1 to 7")
        else:
            days = None
        now = utc_now_iso()
        with self.db.connect() as conn:
            if (
                conn.execute(
                    "SELECT id FROM patients WHERE id = ?", (patient_id,)
                ).fetchone()
                is None
            ):
                raise ValueError(f"Patient {patient_id} does not exist")
            if (
                conn.execute(
                    "SELECT id FROM medications WHERE id = ?", (medication_id,)
                ).fetchone()
                is None
            ):
                raise ValueError(f"Medication {medication_id} does not exist")
            cursor = conn.execute(
                """
                INSERT INTO medication_schedules (
                    patient_id, medication_id, dose_amount, times_of_day_json,
                    days_of_week_json, start_date, end_date, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    patient_id,
                    medication_id,
                    dose_amount,
                    json.dumps(times, ensure_ascii=False),
                    json.dumps(days) if days is not None else None,
                    start,
                    end,
                    now,
                    now,
                ),
            )
            return int(cursor.lastrowid)

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        result = dict(row)
        result["times_of_day"] = json.loads(result.pop("times_of_day_json") or "[]")
        days_raw = result.pop("days_of_week_json")
        result["days_of_week"] = (
            json.loads(days_raw) if days_raw is not None else None
        )
        return result

    def get_schedule(self, schedule_id: int) -> dict[str, Any] | None:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM medication_schedules WHERE id = ?", (schedule_id,)
            ).fetchone()
            return self._row_to_dict(row) if row is not None else None

    def list_for_patient(
        self, patient_id: int, *, active_only: bool = False
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM medication_schedules WHERE patient_id = ?"
        if active_only:
            query += " AND is_active = 1"
        query += " ORDER BY id"
        with self.db.connect() as conn:
            rows = conn.execute(query, (patient_id,)).fetchall()
            return [self._row_to_dict(row) for row in rows]


class AnalysisRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def save_result(
        self,
        result: AnalysisResult,
        *,
        patient_id: int | None = None,
    ) -> int:
        detected_id = (
            result.best_candidate.medication_id
            if result.best_candidate is not None
            else None
        )
        matches_expected = (
            None if result.matches_expected is None else int(result.matches_expected)
        )
        with self.db.connect() as conn:
            if patient_id is not None:
                exists = conn.execute(
                    "SELECT id FROM patients WHERE id = ?", (patient_id,)
                ).fetchone()
                if exists is None:
                    raise ValueError(f"Patient {patient_id} does not exist")
            cursor = conn.execute(
                """
                INSERT INTO analysis_events (
                    patient_id, expected_medication_id, detected_medication_id,
                    decision, confidence, approval_allowed, matches_expected,
                    source, image_ref, ocr_text, ocr_confidence, barcode,
                    top_candidates_json, reasons_json, engine_version,
                    raw_result_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    patient_id,
                    result.expected_medication_id,
                    detected_id,
                    result.decision.value,
                    result.confidence,
                    int(result.approval_allowed),
                    matches_expected,
                    result.source,
                    result.image_ref,
                    result.ocr_text,
                    result.ocr_confidence,
                    result.barcode,
                    json.dumps(
                        [candidate.to_dict() for candidate in result.candidates],
                        ensure_ascii=False,
                    ),
                    json.dumps(list(result.reasons), ensure_ascii=False),
                    result.engine_version,
                    json.dumps(result.to_dict(), ensure_ascii=False),
                    utc_now_iso(),
                ),
            )
            return int(cursor.lastrowid)

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        result = dict(row)
        result["top_candidates"] = json.loads(
            result.pop("top_candidates_json") or "[]"
        )
        result["reasons"] = json.loads(result.pop("reasons_json") or "[]")
        result["raw_result"] = json.loads(result.pop("raw_result_json") or "{}")
        return result

    def get(self, analysis_event_id: int) -> dict[str, Any] | None:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM analysis_events WHERE id = ?", (analysis_event_id,)
            ).fetchone()
            return self._row_to_dict(row) if row is not None else None

    def list_for_patient(
        self, patient_id: int, *, limit: int = 50
    ) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM analysis_events WHERE patient_id = ? "
                "ORDER BY id DESC LIMIT ?",
                (patient_id, limit),
            ).fetchall()
            return [self._row_to_dict(row) for row in rows]

    def list_recent(self, *, limit: int = 50) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM analysis_events ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [self._row_to_dict(row) for row in rows]


class IntakeRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def create(
        self,
        *,
        patient_id: int,
        status: str = "taken",
        medication_id: int | None = None,
        schedule_id: int | None = None,
        analysis_event_id: int | None = None,
        scheduled_for: str | date | datetime | None = None,
        confirmed_by_user: bool = False,
        notes: str | None = None,
    ) -> int:
        if status not in INTAKE_STATUSES:
            raise ValueError(f"Unsupported intake status: {status}")
        scheduled_for = validate_scheduled_for(scheduled_for)
        now = utc_now_iso()
        confirmed_at = now if confirmed_by_user else None
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if (
                conn.execute(
                    "SELECT id FROM patients WHERE id = ?", (patient_id,)
                ).fetchone()
                is None
            ):
                raise ValueError(f"Patient {patient_id} does not exist")
            for table, value, label in (
                ("medications", medication_id, "Medication"),
                ("medication_schedules", schedule_id, "Schedule"),
                ("analysis_events", analysis_event_id, "Analysis event"),
            ):
                if value is not None and (
                    conn.execute(
                        f"SELECT id FROM {table} WHERE id = ?", (value,)
                    ).fetchone()
                    is None
                ):
                    raise ValueError(f"{label} {value} does not exist")
            if status == "taken" and analysis_event_id is not None:
                if conn.execute(
                    "SELECT id FROM intake_logs WHERE analysis_event_id = ?",
                    (analysis_event_id,),
                ).fetchone() is not None:
                    raise AnalysisAlreadyUsedError(
                        f"Analysis event {analysis_event_id} was already used for an intake"
                    )
            if status == "taken" and scheduled_for is not None:
                slot = self._slot_rows(conn, patient_id, ("taken", "missed")).get(
                    (medication_id, _dose_key(scheduled_for))
                )
                if slot is not None and slot["status"] == "taken":
                    raise DuplicateDoseError(
                        f"Dose at {scheduled_for} is already recorded as taken"
                    )
                if slot is not None:
                    conn.execute(
                        """
                        UPDATE intake_logs SET
                            schedule_id = ?, analysis_event_id = ?, status = 'taken',
                            confirmed_by_user = ?, confirmed_at = ?, notes = ?,
                            created_at = ?
                        WHERE id = ?
                        """,
                        (
                            schedule_id,
                            analysis_event_id,
                            int(bool(confirmed_by_user)),
                            confirmed_at,
                            notes,
                            now,
                            slot["id"],
                        ),
                    )
                    return int(slot["id"])
            cursor = conn.execute(
                """
                INSERT INTO intake_logs (
                    patient_id, schedule_id, medication_id, analysis_event_id,
                    scheduled_for, status, confirmed_by_user, confirmed_at,
                    notes, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    patient_id,
                    schedule_id,
                    medication_id,
                    analysis_event_id,
                    _iso_date(scheduled_for),
                    status,
                    int(bool(confirmed_by_user)),
                    confirmed_at,
                    notes,
                    now,
                ),
            )
            return int(cursor.lastrowid)

    @staticmethod
    def _slot_rows(
        conn: sqlite3.Connection, patient_id: int, statuses: Sequence[str]
    ) -> dict[tuple[int | None, str], sqlite3.Row]:
        placeholders = ",".join("?" for _ in statuses)
        rows = conn.execute(
            "SELECT * FROM intake_logs WHERE patient_id = ? "
            "AND scheduled_for IS NOT NULL "
            f"AND status IN ({placeholders}) ORDER BY id",
            (patient_id, *statuses),
        ).fetchall()
        slots: dict[tuple[int | None, str], sqlite3.Row] = {}
        for row in rows:
            key = (row["medication_id"], _dose_key(row["scheduled_for"]))
            if key not in slots or row["status"] == "taken":
                slots[key] = row
        return slots

    def record_missed(
        self,
        patient_id: int,
        doses: Sequence[tuple[int | None, int | None, str]],
    ) -> int:
        """Insert a 'missed' log for each (medication_id, schedule_id, scheduled_for) dose
        that has no log yet; returns the number of rows created."""
        now = utc_now_iso()
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            known = set(self._slot_rows(conn, patient_id, INTAKE_STATUSES))
            created = 0
            for medication_id, schedule_id, scheduled_for in doses:
                key = (medication_id, _dose_key(scheduled_for))
                if key in known:
                    continue
                known.add(key)
                conn.execute(
                    """
                    INSERT INTO intake_logs (
                        patient_id, schedule_id, medication_id, scheduled_for,
                        status, confirmed_by_user, created_at
                    ) VALUES (?, ?, ?, ?, 'missed', 0, ?)
                    """,
                    (patient_id, schedule_id, medication_id, scheduled_for, now),
                )
                created += 1
            return created

    def get(self, intake_id: int) -> dict[str, Any] | None:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM intake_logs WHERE id = ?", (intake_id,)
            ).fetchone()
            return dict(row) if row is not None else None

    def list_for_patient(
        self, patient_id: int, *, limit: int = 100
    ) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM intake_logs WHERE patient_id = ? "
                "ORDER BY COALESCE(scheduled_for, created_at) DESC, id DESC LIMIT ?",
                (patient_id, limit),
            ).fetchall()
            return [dict(row) for row in rows]

    def adherence_summary(
        self,
        patient_id: int,
        *,
        start_date: str | date | None = None,
        end_date: str | date | None = None,
    ) -> dict[str, Any]:
        start = _valid_date(start_date, "start_date")
        end = _valid_date(end_date, "end_date")
        conditions = ["patient_id = ?"]
        params: list[Any] = [patient_id]
        if start is not None:
            conditions.append("substr(COALESCE(scheduled_for, created_at), 1, 10) >= ?")
            params.append(start)
        if end is not None:
            conditions.append("substr(COALESCE(scheduled_for, created_at), 1, 10) <= ?")
            params.append(end)
        where_clause = " AND ".join(conditions)
        with self.db.connect() as conn:
            rows = conn.execute(
                f"SELECT status, COUNT(*) AS count FROM intake_logs "
                f"WHERE {where_clause} GROUP BY status",
                params,
            ).fetchall()
        by_status = {status: 0 for status in INTAKE_STATUSES}
        for row in rows:
            by_status[row["status"]] = int(row["count"])
        total = sum(by_status.values())
        completed = by_status["taken"] + by_status["skipped"] + by_status["missed"]
        adherence_rate = (
            round(by_status["taken"] / completed, 4) if completed else None
        )
        return {
            "patient_id": patient_id,
            "start_date": start,
            "end_date": end,
            "total_logs": total,
            "by_status": by_status,
            "adherence_rate": adherence_rate,
        }


def hash_api_key(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class ApiKeyRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def create(self, *, patient_id: int, phone: str) -> dict[str, Any]:
        phone = _require_text(phone, "phone")
        token = secrets.token_urlsafe(32)
        now = utc_now_iso()
        with self.db.connect() as conn:
            if (
                conn.execute(
                    "SELECT id FROM patients WHERE id = ?", (patient_id,)
                ).fetchone()
                is None
            ):
                raise ValueError(f"Patient {patient_id} does not exist")
            cursor = conn.execute(
                """
                INSERT INTO api_keys (patient_id, phone, key_hash, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (patient_id, phone, hash_api_key(token), now),
            )
            key_id = int(cursor.lastrowid)
        return {
            "id": key_id,
            "patient_id": patient_id,
            "phone": phone,
            "created_at": now,
            "api_key": token,
        }

    def list_all(self) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT id, patient_id, phone, created_at, revoked_at "
                "FROM api_keys ORDER BY id"
            ).fetchall()
            return [dict(row) for row in rows]

    def revoke(self, key_id: int) -> bool:
        with self.db.connect() as conn:
            cursor = conn.execute(
                "UPDATE api_keys SET revoked_at = ? "
                "WHERE id = ? AND revoked_at IS NULL",
                (utc_now_iso(), key_id),
            )
            if cursor.rowcount == 0:
                exists = conn.execute(
                    "SELECT id FROM api_keys WHERE id = ?", (key_id,)
                ).fetchone()
                if exists is None:
                    raise ValueError(f"API key {key_id} does not exist")
                return False
            return True

    def find_active(self, token: str) -> dict[str, Any] | None:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT id, patient_id, phone FROM api_keys "
                "WHERE key_hash = ? AND revoked_at IS NULL",
                (hash_api_key(token),),
            ).fetchone()
            return dict(row) if row is not None else None


class AlertRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def create(
        self,
        *,
        patient_id: int,
        alert_type: str,
        message_tr: str,
        analysis_event_id: int | None = None,
    ) -> int:
        if alert_type not in ALERT_TYPES:
            raise ValueError(f"Unsupported alert type: {alert_type}")
        with self.db.connect() as conn:
            if (
                conn.execute(
                    "SELECT id FROM patients WHERE id = ?", (patient_id,)
                ).fetchone()
                is None
            ):
                raise ValueError(f"Patient {patient_id} does not exist")
            if analysis_event_id is not None and (
                conn.execute(
                    "SELECT id FROM analysis_events WHERE id = ?",
                    (analysis_event_id,),
                ).fetchone()
                is None
            ):
                raise ValueError(f"Analysis event {analysis_event_id} does not exist")
            cursor = conn.execute(
                """
                INSERT INTO alerts (
                    patient_id, analysis_event_id, alert_type, status,
                    message_tr, created_at
                ) VALUES (?, ?, ?, 'pending', ?, ?)
                """,
                (patient_id, analysis_event_id, alert_type, message_tr, utc_now_iso()),
            )
            return int(cursor.lastrowid)

    def get(self, alert_id: int) -> dict[str, Any] | None:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM alerts WHERE id = ?", (alert_id,)
            ).fetchone()
            return dict(row) if row is not None else None

    def list(
        self,
        *,
        patient_id: int | None = None,
        status: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        conditions: list[str] = []
        params: list[Any] = []
        if patient_id is not None:
            conditions.append("patient_id = ?")
            params.append(patient_id)
        if status is not None:
            conditions.append("status = ?")
            params.append(status)
        query = "SELECT * FROM alerts"
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        query += " ORDER BY id DESC LIMIT ?"
        params.append(limit)
        with self.db.connect() as conn:
            rows = conn.execute(query, params).fetchall()
            return [dict(row) for row in rows]
