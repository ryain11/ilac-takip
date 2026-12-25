"""Command-line interface for the analyzer and database backend."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import ssl
import sys
from typing import Any, Sequence

from .analyzer.engine import MedicationAnalyzer
from .analyzer.models import AnalysisRequest
from .analyzer.ocr import OcrUnavailableError, TesseractOcrEngine
from .api_server import create_server
from .db.database import Database
from .db.repository import (
    AlertRepository,
    AnalysisRepository,
    ApiKeyRepository,
    MedicationRepository,
    PatientRepository,
)
from .seed import seed_sample_data
from .services import AnalysisService, IntakeService


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="medassist",
        description="Medication assistant AI analyzer and SQLite database CLI.",
    )
    parser.add_argument(
        "--db",
        default=os.environ.get("MEDASSIST_DB", "data/medassist.db"),
        help="SQLite database path (default: data/medassist.db or MEDASSIST_DB).",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_parser = subparsers.add_parser("init-db", help="Create database schema.")
    init_parser.add_argument(
        "--seed", action="store_true", help="Also insert synthetic sample data."
    )

    seed_parser = subparsers.add_parser(
        "seed", help="Insert synthetic sample data into an initialized database."
    )
    seed_parser.add_argument("--data", help="Path to an alternative seed JSON file.")

    list_meds = subparsers.add_parser(
        "list-medications", help="List registered medications."
    )
    list_meds.add_argument(
        "--include-inactive", action="store_true", help="Include inactive medications."
    )

    analyze_parser = subparsers.add_parser(
        "analyze", help="Run the medication analyzer on OCR text, barcode or image."
    )
    analyze_parser.add_argument("--text", dest="ocr_text", help="OCR text from package.")
    analyze_parser.add_argument("--barcode", help="Barcode or QR code value.")
    analyze_parser.add_argument(
        "--image", help="Image path (requires --text or a configured Tesseract)."
    )
    analyze_parser.add_argument(
        "--ocr-confidence", type=float, help="OCR confidence between 0 and 1."
    )
    analyze_parser.add_argument(
        "--expected-medication-id",
        type=int,
        help="Medication that should be taken at this time.",
    )
    analyze_parser.add_argument("--patient-id", type=int, help="Patient identifier.")
    analyze_parser.add_argument(
        "--no-record", action="store_true", help="Do not persist the analysis event."
    )
    analyze_parser.add_argument(
        "--ocr-engine",
        choices=("tesseract", "none"),
        default="tesseract",
        help="OCR engine to use for --image (default: tesseract).",
    )

    analyses_parser = subparsers.add_parser(
        "list-analyses", help="List stored analysis events."
    )
    analyses_parser.add_argument("--patient-id", type=int)
    analyses_parser.add_argument("--limit", type=int, default=20)

    intake_parser = subparsers.add_parser(
        "record-intake", help="Record a medication intake event."
    )
    intake_parser.add_argument("--patient-id", type=int, required=True)
    intake_parser.add_argument("--medication-id", type=int)
    intake_parser.add_argument("--schedule-id", type=int)
    intake_parser.add_argument("--analysis-id", type=int)
    intake_parser.add_argument(
        "--status",
        choices=("taken", "skipped", "missed", "pending"),
        default="taken",
    )
    intake_parser.add_argument("--scheduled-for", help="ISO date or datetime string.")
    intake_parser.add_argument("--notes")
    intake_parser.add_argument(
        "--unconfirmed",
        action="store_true",
        help="Mark confirmed_by_user as false (not allowed for status=taken).",
    )

    report_parser = subparsers.add_parser(
        "report", help="Show intake adherence summary for a patient."
    )
    report_parser.add_argument("--patient-id", type=int, required=True)
    report_parser.add_argument("--start-date", help="Inclusive ISO date filter.")
    report_parser.add_argument("--end-date", help="Inclusive ISO date filter.")

    alerts_parser = subparsers.add_parser("list-alerts", help="List alert outbox rows.")
    alerts_parser.add_argument("--patient-id", type=int)
    alerts_parser.add_argument("--status")

    patients_parser = subparsers.add_parser(
        "list-patients", help="List patients and their caregivers."
    )
    patients_parser.add_argument("--include-caregivers", action="store_true")

    serve_parser = subparsers.add_parser(
        "serve", help="Run the local HTTP API for the mobile app."
    )
    serve_parser.add_argument("--host", default="127.0.0.1")
    serve_parser.add_argument("--port", type=int, default=8080)
    serve_parser.add_argument(
        "--allow-origin",
        dest="allowed_origins",
        action="append",
        default=[],
        help="Browser origin allowed for CORS (repeatable). Default: none.",
    )
    serve_parser.add_argument("--tls-cert", help="PEM certificate for HTTPS.")
    serve_parser.add_argument("--tls-key", help="PEM private key for HTTPS.")

    create_key_parser = subparsers.add_parser(
        "create-api-key", help="Create an API key for one patient's phone."
    )
    create_key_parser.add_argument("--patient-id", type=int, required=True)
    create_key_parser.add_argument("--phone", required=True, help="Phone label.")

    subparsers.add_parser("list-api-keys", help="List API keys (no secrets).")

    revoke_key_parser = subparsers.add_parser(
        "revoke-api-key", help="Revoke an API key by id."
    )
    revoke_key_parser.add_argument("--id", type=int, required=True)

    return parser


def _require_initialized(db: Database) -> bool:
    if db.is_initialized():
        return True
    print(
        "Database is not initialized. Run: python3 -m medassist --db "
        f"{db.path} init-db --seed",
        file=sys.stderr,
    )
    return False


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        # Redirected output on Windows uses the locale code page, not UTF-8.
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = _build_parser()
    args = parser.parse_args(argv)
    db = Database(
        args.db,
        synchronous=os.environ.get("MEDASSIST_SQLITE_SYNCHRONOUS", "FULL"),
    )

    try:
        if args.command == "init-db":
            db.initialize()
            result: dict[str, Any] = {"database": str(db.path), "initialized": True}
            if args.seed:
                result["seed"] = seed_sample_data(db)
            _print_json(result)
            return 0

        if args.command == "seed":
            _print_json(seed_sample_data(db, data_path=args.data))
            return 0

        if not _require_initialized(db):
            return 2

        if args.command == "serve":
            if (args.tls_cert is None) != (args.tls_key is None):
                parser.error("--tls-cert and --tls-key must be given together")
            try:
                server = create_server(
                    db,
                    host=args.host,
                    port=args.port,
                    allowed_origins=args.allowed_origins,
                    tls_cert=args.tls_cert,
                    tls_key=args.tls_key,
                )
            except (OSError, ssl.SSLError) as exc:
                print(f"Error: {exc}", file=sys.stderr)
                return 2
            scheme = "https" if args.tls_cert else "http"
            url = f"{scheme}://{args.host}:{server.server_port}"
            print(f"MedAssist API listening on {url}", file=sys.stderr)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                server.server_close()
            return 0

        if args.command == "create-api-key":
            key = ApiKeyRepository(db).create(
                patient_id=args.patient_id, phone=args.phone
            )
            print(
                "Store this key now; it cannot be shown again.", file=sys.stderr
            )
            _print_json(key)
            return 0

        if args.command == "list-api-keys":
            _print_json(ApiKeyRepository(db).list_all())
            return 0

        if args.command == "revoke-api-key":
            revoked = ApiKeyRepository(db).revoke(args.id)
            _print_json({"id": args.id, "revoked": revoked})
            return 0

        if args.command == "list-medications":
            meds = MedicationRepository(db).list_all(
                active_only=not args.include_inactive
            )
            _print_json(meds)
            return 0

        if args.command == "list-patients":
            patient_repo = PatientRepository(db)
            patients = patient_repo.list_patients()
            if args.include_caregivers:
                for patient in patients:
                    patient["caregivers"] = patient_repo.list_caregivers_for_patient(
                        patient["id"]
                    )
            _print_json(patients)
            return 0

        if args.command == "analyze":
            if not (args.ocr_text or args.barcode or args.image):
                parser.error("analyze requires at least one of --text, --barcode, --image")
            ocr_engine = None
            if args.image and not args.ocr_text and args.ocr_engine == "tesseract":
                ocr_engine = TesseractOcrEngine()
            analyzer = MedicationAnalyzer(ocr_engine=ocr_engine)
            service = AnalysisService(db, analyzer=analyzer)
            request = AnalysisRequest(
                ocr_text=args.ocr_text,
                barcode=args.barcode,
                image_path=args.image,
                ocr_confidence=args.ocr_confidence,
                expected_medication_id=args.expected_medication_id,
            )
            record = service.analyze(
                request, patient_id=args.patient_id, record=not args.no_record
            )
            payload = record.result.to_dict()
            payload["event_id"] = record.event_id
            payload["alert_id"] = record.alert_id
            _print_json(payload)
            return 0

        if args.command == "list-analyses":
            repo = AnalysisRepository(db)
            events = (
                repo.list_for_patient(args.patient_id, limit=args.limit)
                if args.patient_id is not None
                else repo.list_recent(limit=args.limit)
            )
            _print_json(events)
            return 0

        if args.command == "record-intake":
            service = IntakeService(db)
            intake_id = service.record_intake(
                args.patient_id,
                status=args.status,
                medication_id=args.medication_id,
                schedule_id=args.schedule_id,
                analysis_event_id=args.analysis_id,
                scheduled_for=args.scheduled_for,
                confirmed_by_user=not args.unconfirmed,
                notes=args.notes,
            )
            _print_json(
                {
                    "intake_id": intake_id,
                    "patient_id": args.patient_id,
                    "status": args.status,
                }
            )
            return 0

        if args.command == "report":
            service = IntakeService(db)
            _print_json(
                service.adherence_summary(
                    args.patient_id,
                    start_date=args.start_date,
                    end_date=args.end_date,
                )
            )
            return 0

        if args.command == "list-alerts":
            _print_json(
                AlertRepository(db).list(
                    patient_id=args.patient_id, status=args.status
                )
            )
            return 0

    except (
        ValueError,
        OcrUnavailableError,
        FileNotFoundError,
        sqlite3.DatabaseError,
    ) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    parser.error(f"Unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
