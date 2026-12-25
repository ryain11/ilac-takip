"""Small stdlib HTTP API exposing the analyzer and database to the mobile app."""

from __future__ import annotations

import base64
import binascii
import json
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .analyzer.engine import MedicationAnalyzer
from .analyzer.models import AnalysisRequest
from .analyzer.ocr import OcrUnavailableError, TesseractOcrEngine
from .db.database import Database
from .db.repository import (
    AlertRepository,
    AnalysisAlreadyUsedError,
    DuplicateDoseError,
    IntakeRepository,
    MedicationRepository,
    PatientRepository,
    ScheduleRepository,
)
from .services import AnalysisService, IntakeService

MAX_BODY_BYTES = 20 * 1024 * 1024


class MedAssistApiServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address: tuple[str, int], db: Database) -> None:
        super().__init__(server_address, ApiRequestHandler)
        self.db = db


class ApiRequestHandler(BaseHTTPRequestHandler):
    server: MedAssistApiServer  # type: ignore[assignment]

    server_version = "MedAssistAPI/1.0"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # Keep CLI output clean; uncomment for debugging.
        return

    def _send_json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length == 0:
            return {}
        if length < 0 or length > MAX_BODY_BYTES:
            raise ValueError("Request body size is not allowed")
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("Request body must be valid JSON") from exc
        if not isinstance(payload, dict):
            raise ValueError("Request body must be a JSON object")
        return payload

    def _patient_id_from_query(self, query: dict[str, list[str]]) -> int | None:
        values = query.get("patient_id")
        if not values:
            return None
        return int(values[0])

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlsplit(self.path)
        path = parsed.path.rstrip("/") or "/"
        parts = [part for part in path.split("/") if part]
        query = parse_qs(parsed.query)
        db = self.server.db
        try:
            if path == "/api/health":
                self._send_json(
                    200,
                    {
                        "status": "ok",
                        "schema_version": db.schema_version(),
                        "database": str(db.path),
                    },
                )
                return

            if path == "/api/medications":
                medications = MedicationRepository(db).list_all(active_only=True)
                self._send_json(200, medications)
                return

            if path == "/api/patients":
                patient_repo = PatientRepository(db)
                patients = patient_repo.list_patients()
                for patient in patients:
                    patient["caregivers"] = patient_repo.list_caregivers_for_patient(
                        patient["id"]
                    )
                self._send_json(200, patients)
                return

            if len(parts) >= 3 and parts[:2] == ["api", "patients"]:
                try:
                    patient_id = int(parts[2])
                except ValueError:
                    self._send_json(400, {"error": "Invalid patient id"})
                    return
                patient_repo = PatientRepository(db)
                patient = patient_repo.get_patient(patient_id)
                if patient is None:
                    self._send_json(404, {"error": "Patient not found"})
                    return

                if len(parts) == 3:
                    patient["caregivers"] = patient_repo.list_caregivers_for_patient(
                        patient_id
                    )
                    self._send_json(200, patient)
                    return

                action = parts[3]
                if action == "schedules":
                    medication_repo = MedicationRepository(db)
                    schedules = ScheduleRepository(db).list_for_patient(
                        patient_id, active_only=True
                    )
                    for schedule in schedules:
                        schedule["medication"] = medication_repo.get(
                            schedule["medication_id"]
                        )
                    self._send_json(200, schedules)
                    return

                if action == "summary":
                    summary = IntakeService(db).adherence_summary(
                        patient_id,
                        start_date=(query.get("start_date") or [None])[0],
                        end_date=(query.get("end_date") or [None])[0],
                    )
                    self._send_json(200, summary)
                    return

                if action == "intakes":
                    limit = int((query.get("limit") or ["50"])[0])
                    intakes = IntakeRepository(db).list_for_patient(
                        patient_id, limit=limit
                    )
                    self._send_json(200, intakes)
                    return

                if action == "alerts":
                    alerts = AlertRepository(db).list(
                        patient_id=patient_id,
                        status=(query.get("status") or [None])[0],
                        limit=int((query.get("limit") or ["50"])[0]),
                    )
                    self._send_json(200, alerts)
                    return

                self._send_json(404, {"error": "Unknown patient endpoint"})
                return

            if path == "/api/alerts":
                alerts = AlertRepository(db).list(
                    patient_id=self._patient_id_from_query(query),
                    status=(query.get("status") or [None])[0],
                    limit=int((query.get("limit") or ["50"])[0]),
                )
                self._send_json(200, alerts)
                return

            self._send_json(404, {"error": "Not found"})
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
        except Exception as exc:  # pragma: no cover - defensive API boundary
            self._send_json(500, {"error": f"Internal server error: {exc}"})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlsplit(self.path)
        path = parsed.path.rstrip("/") or "/"
        db = self.server.db
        try:
            body = self._read_json_body()

            if path == "/api/analyze":
                self._handle_analyze(db, body)
                return

            if path == "/api/intakes":
                patient_id = body.get("patient_id")
                if not isinstance(patient_id, int):
                    raise ValueError("patient_id is required")
                service = IntakeService(db)
                intake_id = service.record_intake(
                    patient_id,
                    status=str(body.get("status", "taken")),
                    medication_id=body.get("medication_id"),
                    schedule_id=body.get("schedule_id"),
                    analysis_event_id=body.get("analysis_event_id"),
                    scheduled_for=body.get("scheduled_for"),
                    confirmed_by_user=body.get("confirmed_by_user") is True,
                    notes=body.get("notes"),
                )
                self._send_json(
                    201,
                    {
                        "intake_id": intake_id,
                        "intake": IntakeRepository(db).get(intake_id),
                    },
                )
                return

            self._send_json(404, {"error": "Not found"})
        except (DuplicateDoseError, AnalysisAlreadyUsedError) as exc:
            self._send_json(409, {"error": str(exc), "code": exc.code})
        except (ValueError, OcrUnavailableError, FileNotFoundError) as exc:
            self._send_json(400, {"error": str(exc)})
        except Exception as exc:  # pragma: no cover - defensive API boundary
            self._send_json(500, {"error": f"Internal server error: {exc}"})

    def _handle_analyze(self, db: Database, body: dict[str, Any]) -> None:
        ocr_text = body.get("text") or body.get("ocr_text")
        barcode = body.get("barcode")
        image_base64 = body.get("image_base64")
        image_path: Path | None = None
        temporary_file = None
        try:
            if image_base64:
                try:
                    raw = base64.b64decode(image_base64, validate=True)
                except (binascii.Error, ValueError) as exc:
                    raise ValueError("image_base64 is not valid base64") from exc
                temporary_file = tempfile.NamedTemporaryFile(
                    suffix=".jpg", delete=False
                )
                temporary_file.write(raw)
                temporary_file.close()
                image_path = Path(temporary_file.name)

            if not (ocr_text or barcode or image_path):
                raise ValueError(
                    "Provide at least one of text, barcode or image_base64"
                )

            analyzer = (
                MedicationAnalyzer(ocr_engine=TesseractOcrEngine())
                if image_path is not None and not ocr_text
                else None
            )
            service = AnalysisService(db, analyzer=analyzer)
            patient_id = body.get("patient_id")
            if patient_id is not None and not isinstance(patient_id, int):
                raise ValueError("patient_id must be an integer")
            request = AnalysisRequest(
                ocr_text=ocr_text,
                barcode=barcode,
                image_path=str(image_path) if image_path is not None else None,
                ocr_confidence=body.get("ocr_confidence"),
                expected_medication_id=body.get("expected_medication_id"),
            )
            record = service.analyze(
                request,
                patient_id=patient_id,
                record=bool(body.get("record", True)),
            )
            payload = record.result.to_dict()
            payload["event_id"] = record.event_id
            payload["alert_id"] = record.alert_id
            self._send_json(200, payload)
        finally:
            if temporary_file is not None:
                Path(temporary_file.name).unlink(missing_ok=True)


def create_server(
    db: Database, host: str = "127.0.0.1", port: int = 8080
) -> MedAssistApiServer:
    return MedAssistApiServer((host, port), db)
