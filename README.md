# MedAssist — AI Analyzer & Database Backend

This repository currently contains **only the two backend building blocks** of the AI-assisted medication tracking project described in `../text.txt`:

1. **AI analyzer system** — Turkish-aware OCR text/barcode analysis with safe medication decisions.
2. **Local database** — SQLite schema and repositories for medications, patients, schedules, analysis audit events, intake confirmations and caregiver alerts.

The Flutter mobile app, camera/ML Kit integration, Firebase services, TTS, UI and notifications delivery are **not** part of this phase yet. The code, identifiers and technical documentation are in English; user-facing messages (for example alert text) and the companion [`README.tr.md`](README.tr.md) are in Turkish.

> This is a prototype backend. It is not a medical device and does not provide diagnosis or dosage advice. All sample data in `medassist/data/sample_data.json` is synthetic.

## Quick start

No third-party packages are required for the core functionality (Python 3.11+, tested on 3.13, uses stdlib `sqlite3`). Pillow + numpy are used optionally for image quality checks.

```bash
cd /root/medassist

# Create database schema and insert synthetic sample data
python3 -m medassist --db data/medassist.db init-db --seed

# List registered medications
python3 -m medassist --db data/medassist.db list-medications

# Analyze a correct medication for the expected schedule item
python3 -m medassist --db data/medassist.db analyze \
  --patient-id 1 --text "Ağrıkes 500 mg Tablet" --expected-medication-id 1

# Analyze a wrong medication (creates a Turkish wrong-medication alert)
python3 -m medassist --db data/medassist.db analyze \
  --patient-id 1 --text "ŞekerDenge 10 mg Tablet" --expected-medication-id 1

# Barcode-only analysis
python3 -m medassist --db data/medassist.db analyze --barcode 8690000000001

# Record a user-confirmed intake linked to an approved analysis event
python3 -m medassist --db data/medassist.db record-intake \
  --patient-id 1 --analysis-id 1 --scheduled-for 2026-01-02T08:00:00Z

# Show adherence summary and alerts
python3 -m medassist --db data/medassist.db report --patient-id 1
python3 -m medassist --db data/medassist.db list-alerts --patient-id 1
```

`--db` is a global option and must appear **before** the subcommand. If omitted, the CLI uses `MEDASSIST_DB` or `data/medassist.db` relative to the current directory. Run commands from `/root/medassist` so the `medassist` package is importable.

### Run tests

```bash
cd /root/medassist
python3 -m unittest discover -s tests -v
```

`pytest` is not installed in this environment; tests use stdlib `unittest`.

## What is implemented

### AI analyzer (`medassist/analyzer/`)

- **Turkish text normalization** (`normalizer.py`): folds Turkish characters (`İ/I/ı/ğ/ü/ş/ö/ç`), case, punctuation and decimal commas; normalizes units (`500MG` → `500 mg`). Dosage strengths are converted to canonical units (`0.5 g` = `500 mg`, `1000 mcg` = `1 mg`).
- **Fuzzy matching** (`matching.py`): compares OCR text against registered medication names, aliases and active ingredients. Form words (`tablet`, `şurup`, etc.) and extra OCR words do not prevent a match. Active-ingredient-only matches are capped at `0.60` and can never be auto-approved.
- **Barcode / QR lookup**: exact normalized identifier match against the database catalog.
- **Safety decision engine** (`engine.py`): returns `match`, `mismatch`, `uncertain` or `unknown` plus `approval_allowed`, confidence, reason codes and ranked candidates.
- **Pluggable OCR** (`ocr.py`): `TesseractOcrEngine` is an optional adapter; Tesseract is not installed here. The future mobile app can send `ocr_text`/`barcode` from Google ML Kit / Mobile Scanner directly to `AnalysisRequest`.
- **Image quality check** (`quality.py`, optional Pillow/numpy): checks dimensions, brightness and sharpness; bad images block approval.
- **Audit**: analysis results are stored in `analysis_events` with raw result JSON and reason codes.

#### Decision rules

| Condition | Decision | `approval_allowed` |
|---|---|---|
| Clear text match ≥ `0.85`, margin ≥ `0.12`, no conflicts | `match` | `true` |
| Clear match that differs from `expected_medication_id` | `mismatch` | `false` |
| Score between `0.55` and `0.85`, ambiguous candidates, strength conflict, active-ingredient-only, low OCR confidence (< `0.75`), low image quality, or barcode/text conflict | `uncertain` | `false` |
| No usable candidates / barcode or text not found | `unknown` | `false` |

Additional invariants:

- Strength conflicts (for example OCR says `1000 mg` for a registered `500 mg` product) cap confidence at `0.60` and block approval.
- A barcode match is considered authoritative only if OCR text does not confidently identify a different medication and OCR strengths do not conflict.
- `approval_allowed` only means recognition is reliable enough to present for user confirmation; it never replaces user confirmation.
- Thresholds are configurable via `AnalyzerConfig`.

### Database (`medassist/db/`)

SQLite schema (`schema.sql`) with foreign keys enabled. Core tables:

| Table | Purpose |
|---|---|
| `medications` | Registered drug catalog with Turkish usage instructions |
| `medication_identifiers` | Barcodes, QR codes and name aliases (unique per type) |
| `patients`, `caregivers`, `caregiver_links` | Patient and family caregiver records |
| `medication_schedules` | Dose, times (`HH:MM`), days, start/end dates |
| `analysis_events` | Immutable analyzer audit record: decision, confidence, candidates, reasons, OCR/barcode inputs |
| `intake_logs` | User-confirmed/skipped/missed intake records linked optionally to schedules and analysis events |
| `alerts` | Outbox for caregiver notifications (`pending`/`sent`/`failed`/`cancelled`); currently wrong-medication alerts are created |
| `v_intake_daily` | View aggregating intake logs by patient/day/status |

Repositories (`repository.py`) provide CRUD and query helpers. `Database.initialize()` is idempotent and records schema version `1` in `schema_migrations`; it is **not** a full ALTER-based migration runner yet, so schema changes require handling existing database files explicitly.

Services (`services.py`) connect the layers:

- `AnalysisService.analyze(request, patient_id=..., record=True)` stores the analysis event and creates a Turkish `wrong_medication` alert on `mismatch` only.
- `IntakeService.record_intake(...)` requires `confirmed_by_user=True` for `status="taken"` and only allows linking an `analysis_event_id` when the event is an approved `match`.
- `IntakeService.adherence_summary(...)` returns counts by status and `adherence_rate` over completed (`taken`/`skipped`/`missed`) logs; pending logs are excluded from the denominator.

### Sample data

`medassist/data/sample_data.json` contains synthetic medications, one patient, one caregiver and schedules. Seeding is idempotent: `seed_sample_data()` skips insertion if medications or patients already exist.

## Project layout

```
medassist/
├── README.md
├── README.tr.md
├── medassist/
│   ├── cli.py
│   ├── services.py
│   ├── seed.py
│   ├── models.py
│   ├── data/sample_data.json
│   ├── analyzer/
│   │   ├── engine.py
│   │   ├── matching.py
│   │   ├── models.py
│   │   ├── normalizer.py
│   │   ├── ocr.py
│   │   └── quality.py
│   └── db/
│       ├── database.py
│       ├── repository.py
│       └── schema.sql
└── tests/
```

## Out of scope / next steps

- Flutter Android/iOS app and senior-friendly UI (per `../text.txt`).
- Real OCR/vision integration on device (ML Kit) or server-side Tesseract.
- Firebase Auth/Firestore/FCM/Cloud Functions synchronization and actual alert delivery.
- TTS playback, reminder scheduling worker, report UI and Firebase-backed multi-device sync.
- Schema migration runner for future versions beyond version 1.
