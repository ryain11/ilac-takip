# MedAssist — AI Analyzer & Database Backend

This repository contains the backend and a companion **React Native (Expo)** mobile app for the AI-assisted medication tracking project:

1. **AI analyzer system** — Turkish-aware OCR text/barcode analysis with safe medication decisions.
2. **Local database** — SQLite schema and repositories for medications, patients, schedules, analysis audit events, intake confirmations and caregiver alerts.
3. **Mobile app (`mobile/`)** — senior-friendly Turkish interface with voice feedback (`expo-speech`), camera/barcode scanning, medication schedules, confirmed intake logging and a caregiver summary. It talks to the new local HTTP API (`medassist serve`) and falls back to synthetic demo data when the server is unreachable.

Firebase services and actual Telegram message delivery are **not** implemented yet. The code, identifiers and technical documentation are in English; user-facing messages (for example alert text) and the companion [`README.tr.md`](README.tr.md) are in Turkish.

> This is a prototype backend. It is not a medical device and does not provide diagnosis or dosage advice. All sample data in `medassist/data/sample_data.json` is synthetic.

## Build

One command installs the build dependencies and creates the build. It needs only Python 3.11+ and an internet connection.

```bash
python3 build.py --api-url http://<server-ip>:8080   # database + Android APK
python3 build.py database                            # database and API server only
python3 build.py android --api-url http://<server-ip>:8080
python3 build.py web
python3 build.py --help
```

On Windows use `py build.py`.

| Target | Output | Installs |
|---|---|---|
| `database` | `build/database/` (`medassist.db`, server code, `serve.py`) | Pillow and numpy into `build/database/vendor` |
| `android` | `build/mobile/android/medassist.apk` (`.aab` with `--aab`) | npm packages, Node.js, JDK 17, Android SDK |
| `web` | `build/mobile/web/` | npm packages, Node.js |

Run the built server with `python3 build/database/serve.py --host 0.0.0.0`.

- A suitable Node.js or JDK 17 already on the computer is reused; otherwise it is downloaded into `.toolchain/`. No admin rights are needed.
- The first Android build asks you to accept the Android SDK licenses (`--accept-licenses` skips the prompt). It downloads several GB; allow about 15 GB of free disk and preferably 8 GB of RAM or more.
- Android builds need x86_64 Linux or Windows, or macOS. On Windows keep the project in a short path such as `C:\medassist`. iOS builds are not covered.
- Reading camera photos needs Tesseract on the server. `--install-ocr` installs it with `apt-get` (uses `sudo`) or Homebrew; on Windows install it manually.
- Rebuilding keeps the existing database. `--fresh-db` renames it and creates a new one; `--no-seed` skips the synthetic sample data.
- `--skip-optional` omits Pillow and numpy (no image quality check). `--arch` selects the Android CPU types (default `arm64-v8a,armeabi-v7a`).
- The APK is signed with the public debug key (testing only). Plain HTTP is allowed unless `--api-url` uses `https://`.
- Each Android build regenerates `mobile/android/`, so do not edit that folder by hand.

## Quick start

No third-party packages are required for the core functionality (Python 3.11+, tested on 3.13, uses stdlib `sqlite3`). Pillow + numpy are used optionally for image quality checks.

```bash
cd <repo-root>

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

`--db` is a global option and must appear **before** the subcommand. If omitted, the CLI uses `MEDASSIST_DB` or `data/medassist.db` relative to the current directory. Run commands from the repository root so the `medassist` package is importable.

### Run tests

```bash
cd <repo-root>
python3 -m unittest discover -s tests -v
```

`pytest` is not installed in this environment; tests use stdlib `unittest`.

### Run the local HTTP API

```bash
python3 -m medassist --db data/medassist.db init-db --seed
python3 -m medassist --db data/medassist.db serve --host 0.0.0.0 --port 8080
```

Endpoints include `GET /api/health`, `/api/medications`, `/api/patients`, `/api/patients/{id}/schedules|summary|intakes|alerts`, and `POST /api/analyze`, `POST /api/intakes`. Request bodies are limited to 20 MB. `POST /api/intakes` only records `taken` when `confirmed_by_user` is explicitly `true`. The server uses the Python stdlib and has no authentication; use it only on a trusted local network.

### Mobile app (React Native / Expo)

The app lives in `mobile/` (Expo SDK 58, Expo Router, TypeScript). It includes: Bugün (next dose + today's schedule + voice reminder), Tara (camera/live barcode scan, manual OCR/barcode fallback, voice result, confirmed "İlacımı Aldım"), İlaçlarım (large-print medication instructions) and Yakınım (adherence summary, alerts, recent intakes, Telegram outbox view).

```bash
cd mobile
npm install
npm run typecheck
npm run lint
npx expo export --platform web   # optional bundle check

# Point the app at the API and start Expo
EXPO_PUBLIC_API_URL=http://<server-ip>:8080 npx expo start
```

Defaults when `EXPO_PUBLIC_API_URL` is unset: Android emulator `http://10.0.2.2:8080`, iOS/web `http://127.0.0.1:8080`. For a physical phone use your computer's LAN IP and start the API with `--host 0.0.0.0`. Server-side camera OCR via `image_base64` requires the `tesseract` binary with Turkish data (`tesseract-ocr`, `tesseract-ocr-tur`); if it is unavailable, type the package text or barcode into the app instead. When a scan is checked against a dose, changing the selected dose or inputs clears the old result, and after a confirmed intake the old image/text/barcode are cleared so the package is not reused for the next dose. Demo mode uses a local analyzer with the same safety rules. If the API cannot be reached when the app starts, it shows labelled demo data. Once real data has loaded, it is never replaced with demo data, and analysis and intake confirmation report an error while the server is unreachable.

## What is implemented

### AI analyzer (`medassist/analyzer/`)

- **Turkish text normalization** (`normalizer.py`): folds Turkish characters (`İ/I/ı/ğ/ü/ş/ö/ç`), case, punctuation and decimal commas; normalizes units (`500MG` → `500 mg`). Dosage strengths are converted to canonical units (`0.5 g` = `500 mg`, `1000 mcg` = `1 mg`).
- **Fuzzy matching** (`matching.py`): compares OCR text against registered medication names, aliases and active ingredients. Form words (`tablet`, `şurup`, etc.) and extra OCR words do not prevent a match. Active-ingredient-only matches are capped at `0.60` and can never be auto-approved.
- **Barcode / QR lookup**: exact normalized identifier match against the database catalog.
- **Safety decision engine** (`engine.py`): returns `match`, `mismatch`, `uncertain` or `unknown` plus `approval_allowed`, confidence, reason codes and ranked candidates.
- **Pluggable OCR** (`ocr.py`): `TesseractOcrEngine` is an optional adapter that reports length-weighted average word confidence from Tesseract TSV output, so poorly read photos are not approved. The mobile app sends `image_base64` for server-side OCR or `ocr_text`/`barcode` from the device directly to `AnalysisRequest`.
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
- `IntakeService.record_intake(...)` requires `confirmed_by_user=True` for `status="taken"` (the HTTP API requires it to be sent explicitly), requires any `schedule_id` to belong to the same patient and medication, and only allows linking an `analysis_event_id` when the event is an approved `match`.
- `IntakeService.adherence_summary(...)` returns counts by status and `adherence_rate` over completed (`taken`/`skipped`/`missed`) logs; pending logs are excluded from the denominator.

### Sample data

`medassist/data/sample_data.json` contains synthetic medications, one patient, one caregiver and schedules. Seeding is idempotent: `seed_sample_data()` skips insertion if medications or patients already exist.

## Project layout

```
.
├── README.md
├── README.tr.md
├── build.py
├── buildsystem/
├── medassist/
│   ├── cli.py
│   ├── api_server.py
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
├── mobile/
│   ├── src/app/(tabs)/
│   ├── src/components/
│   └── src/lib/
└── tests/
```

## Out of scope / next steps

- On-device OCR (ML Kit) integration; the mobile app currently sends images to the server's optional Tesseract OCR.
- Firebase Auth/Firestore/FCM/Cloud Functions synchronization and actual Telegram message delivery.
- Background reminder scheduling worker and Firebase-backed multi-device sync.
- Schema migration runner for future versions beyond version 1.
