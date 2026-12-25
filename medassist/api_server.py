"""Small stdlib HTTP API exposing the analyzer and database to the mobile app."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import logging
import math
import os
import ssl
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import parse_qs, urlsplit

from .analyzer.engine import MedicationAnalyzer
from .analyzer.models import AnalysisRequest
from .analyzer.ocr import OcrUnavailableError, TesseractOcrEngine
from .db.database import Database
from .db.repository import (
    AlertRepository,
    AnalysisAlreadyUsedError,
    ApiKeyRepository,
    DuplicateDoseError,
    IntakeRepository,
    MedicationRepository,
    PatientRepository,
    ScheduleRepository,
)
from .services import AnalysisService, IntakeService

MAX_BODY_BYTES = 20 * 1024 * 1024
MAX_LIMIT = 500
DEFAULT_LIMIT = 50
DEFAULT_ERROR_CODES = {
    400: "invalid_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    500: "internal_error",
}

logger = logging.getLogger(__name__)


class ApiError(Exception):
    def __init__(self, status: int, message: str, code: str | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.code = code or DEFAULT_ERROR_CODES.get(status, "error")


class MedAssistApiServer(ThreadingHTTPServer):
    daemon_threads = True
    # SO_REUSEADDR lets a second server share a port on Windows; keep it off there.
    allow_reuse_address = os.name != "nt"

    def __init__(
        self,
        server_address: tuple[str, int],
        db: Database,
        *,
        allowed_origins: Iterable[str] = (),
    ) -> None:
        super().__init__(server_address, ApiRequestHandler)
        self.db = db
        self.allowed_origins = frozenset(allowed_origins)


def _reject_constant(name: str) -> None:
    raise ValueError("Request body must be valid JSON; NaN and Infinity are not allowed")


def _query_int(query: dict[str, list[str]], name: str) -> int | None:
    values = query.get(name)
    if not values:
        return None
    try:
        return int(values[0])
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc


def _query_limit(query: dict[str, list[str]]) -> int:
    limit = _query_int(query, "limit")
    if limit is None:
        return DEFAULT_LIMIT
    if not 1 <= limit <= MAX_LIMIT:
        raise ValueError(f"limit must be between 1 and {MAX_LIMIT}")
    return limit


def _body_str(body: dict[str, Any], name: str) -> str | None:
    value = body.get(name)
    if value is None or isinstance(value, str):
        return value
    raise ValueError(f"{name} must be a string")


def _body_int(body: dict[str, Any], name: str) -> int | None:
    value = body.get(name)
    if value is None or (isinstance(value, int) and not isinstance(value, bool)):
        return value
    raise ValueError(f"{name} must be an integer")


def _body_number(body: dict[str, Any], name: str) -> float | None:
    value = body.get(name)
    if value is None:
        return None
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
    ):
        raise ValueError(f"{name} must be a finite number")
    return float(value)


def _body_bool(body: dict[str, Any], name: str, default: bool) -> bool:
    value = body.get(name, default)
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be true or false")
    return value


def _body_int_list(body: dict[str, Any], name: str) -> tuple[int, ...] | None:
    value = body.get(name)
    if value is None:
        return None
    if not isinstance(value, list) or any(
        isinstance(item, bool) or not isinstance(item, int) for item in value
    ):
        raise ValueError(f"{name} must be a list of integers")
    return tuple(value)


class ApiRequestHandler(BaseHTTPRequestHandler):
    server: MedAssistApiServer  # type: ignore[assignment]

    server_version = "MedAssistAPI/1.0"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # Keep CLI output clean; uncomment for debugging.
        return

    def _send_cors_headers(self) -> None:
        origin = self.headers.get("Origin")
        if origin is not None and origin in self.server.allowed_origins:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header(
                "Access-Control-Allow-Headers", "Authorization, Content-Type"
            )
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Vary", "Origin")

    def _send_json(
        self,
        status: int,
        payload: Any,
        headers: dict[str, str] | None = None,
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self._send_cors_headers()
        self.end_headers()
        self.wfile.write(body)

    def _send_error(self, error: ApiError) -> None:
        headers = None
        if error.status == 401:
            headers = {"WWW-Authenticate": 'Bearer realm="medassist"'}
        self._send_json(
            error.status, {"error": error.message, "code": error.code}, headers
        )

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self._send_cors_headers()
        self.end_headers()

    def _read_json_body(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError as exc:
            raise ValueError("Content-Length header is not valid") from exc
        if length == 0:
            return {}
        if length < 0 or length > MAX_BODY_BYTES:
            raise ValueError("Request body size is not allowed")
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"), parse_constant=_reject_constant)
        except ValueError as exc:
            raise ValueError("Request body must be valid JSON") from exc
        if not isinstance(payload, dict):
            raise ValueError("Request body must be a JSON object")
        return payload

    def _authenticate(self) -> dict[str, Any]:
        scheme, _, token = self.headers.get("Authorization", "").partition(" ")
        token = token.strip()
        if scheme.lower() != "bearer" or not token:
            raise ApiError(401, "Missing or invalid API key")
        key = ApiKeyRepository(self.server.db).find_active(token)
        if key is None:
            raise ApiError(401, "Missing or invalid API key")
        return key

    @staticmethod
    def _check_patient_scope(key: dict[str, Any], patient_id: int | None) -> int:
        if patient_id is None:
            return int(key["patient_id"])
        if patient_id != key["patient_id"]:
            raise ApiError(403, "This API key cannot access that patient")
        return patient_id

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
                    },
                )
                return

            key = self._authenticate()

            if path == "/api/medications":
                medications = MedicationRepository(db).list_all(active_only=True)
                self._send_json(200, medications)
                return

            if path == "/api/patients":
                patient_repo = PatientRepository(db)
                patient = patient_repo.get_patient(key["patient_id"])
                patients = [patient] if patient is not None else []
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
                    raise ApiError(400, "Invalid patient id") from None
                self._check_patient_scope(key, patient_id)
                patient_repo = PatientRepository(db)
                patient = patient_repo.get_patient(patient_id)
                if patient is None:
                    raise ApiError(404, "Patient not found")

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
                    intakes = IntakeRepository(db).list_for_patient(
                        patient_id, limit=_query_limit(query)
                    )
                    self._send_json(200, intakes)
                    return

                if action == "alerts":
                    alerts = AlertRepository(db).list(
                        patient_id=patient_id,
                        status=(query.get("status") or [None])[0],
                        limit=_query_limit(query),
                    )
                    self._send_json(200, alerts)
                    return

                raise ApiError(404, "Unknown patient endpoint")

            if path == "/api/alerts":
                alerts = AlertRepository(db).list(
                    patient_id=self._check_patient_scope(
                        key, _query_int(query, "patient_id")
                    ),
                    status=(query.get("status") or [None])[0],
                    limit=_query_limit(query),
                )
                self._send_json(200, alerts)
                return

            self._send_json(404, {"error": "Not found", "code": "not_found"})
        except ApiError as exc:
            self._send_error(exc)
        except ValueError as exc:
            self._send_error(ApiError(400, str(exc)))
        except Exception:  # pragma: no cover - defensive API boundary
            logger.exception("Unhandled error while serving GET %s", self.path)
            self._send_error(ApiError(500, "Internal server error"))

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlsplit(self.path)
        path = parsed.path.rstrip("/") or "/"
        db = self.server.db
        try:
            body = self._read_json_body()
            key = self._authenticate()

            if path == "/api/analyze":
                self._handle_analyze(db, key, body)
                return

            if path == "/api/intakes":
                patient_id = _body_int(body, "patient_id")
                if patient_id is None:
                    raise ValueError("patient_id is required")
                patient_id = self._check_patient_scope(key, patient_id)
                status = _body_str(body, "status")
                if status is None:
                    status = "taken"
                service = IntakeService(db)
                intake_id = service.record_intake(
                    patient_id,
                    status=status,
                    medication_id=_body_int(body, "medication_id"),
                    schedule_id=_body_int(body, "schedule_id"),
                    analysis_event_id=_body_int(body, "analysis_event_id"),
                    scheduled_for=_body_str(body, "scheduled_for"),
                    confirmed_by_user=body.get("confirmed_by_user") is True,
                    notes=_body_str(body, "notes"),
                )
                self._send_json(
                    201,
                    {
                        "intake_id": intake_id,
                        "intake": IntakeRepository(db).get(intake_id),
                    },
                )
                return

            self._send_json(404, {"error": "Not found", "code": "not_found"})
        except (DuplicateDoseError, AnalysisAlreadyUsedError) as exc:
            self._send_error(ApiError(409, str(exc), code=exc.code))
        except ApiError as exc:
            self._send_error(exc)
        except (ValueError, OcrUnavailableError, FileNotFoundError) as exc:
            self._send_error(ApiError(400, str(exc)))
        except Exception:  # pragma: no cover - defensive API boundary
            logger.exception("Unhandled error while serving POST %s", self.path)
            self._send_error(ApiError(500, "Internal server error"))

    def _handle_analyze(
        self, db: Database, key: dict[str, Any], body: dict[str, Any]
    ) -> None:
        ocr_text = _body_str(body, "text") or _body_str(body, "ocr_text")
        barcode = _body_str(body, "barcode")
        image_base64 = _body_str(body, "image_base64")
        ocr_confidence = _body_number(body, "ocr_confidence")
        expected_medication_id = _body_int(body, "expected_medication_id")
        also_due_medication_ids = _body_int_list(body, "also_due_medication_ids")
        patient_id = self._check_patient_scope(key, _body_int(body, "patient_id"))
        should_record = _body_bool(body, "record", True)
        image_path: Path | None = None
        image_ref: str | None = None
        temporary_file = None
        try:
            if image_base64:
                try:
                    raw = base64.b64decode(image_base64, validate=True)
                except (binascii.Error, ValueError) as exc:
                    raise ValueError("image_base64 is not valid base64") from exc
                image_ref = hashlib.sha256(raw).hexdigest()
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
            extra: dict[str, Any] = {}
            if also_due_medication_ids is not None:
                extra["also_due_medication_ids"] = also_due_medication_ids
            request = AnalysisRequest(
                ocr_text=ocr_text,
                barcode=barcode,
                image_path=str(image_path) if image_path is not None else None,
                ocr_confidence=ocr_confidence,
                expected_medication_id=expected_medication_id,
                **extra,
            )
            record = service.analyze(
                request,
                patient_id=patient_id,
                record=should_record,
                image_ref=image_ref,
            )
            payload = record.result.to_dict()
            payload["event_id"] = record.event_id
            payload["alert_id"] = record.alert_id
            self._send_json(200, payload)
        finally:
            if temporary_file is not None:
                Path(temporary_file.name).unlink(missing_ok=True)


def create_server(
    db: Database,
    host: str = "127.0.0.1",
    port: int = 8080,
    *,
    allowed_origins: Iterable[str] = (),
    tls_cert: str | None = None,
    tls_key: str | None = None,
) -> MedAssistApiServer:
    server = MedAssistApiServer((host, port), db, allowed_origins=allowed_origins)
    if tls_cert is not None:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(tls_cert, tls_key)
        server.socket = context.wrap_socket(
            server.socket, server_side=True, do_handshake_on_connect=False
        )
    return server
