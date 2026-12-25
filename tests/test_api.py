import base64
import dataclasses
import hashlib
import json
import os
import ssl
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from medassist.analyzer.models import AnalysisRequest
from medassist.api_server import MedAssistApiServer, create_server
from medassist.db.database import Database
from medassist.db.repository import AnalysisRepository, ApiKeyRepository, PatientRepository
from medassist.seed import seed_sample_data
from medassist.services import AnalysisService


class ApiTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "api.db", synchronous="OFF")
        self.db.initialize()
        seed_sample_data(self.db)
        self.patient_id = PatientRepository(self.db).list_patients()[0]["id"]
        self.other_patient_id = PatientRepository(self.db).create_patient("Başka Hasta")
        self.api_key = ApiKeyRepository(self.db).create(
            patient_id=self.patient_id, phone="+905550000001"
        )["api_key"]
        self.server = create_server(self.db, host="127.0.0.1", port=0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self._tmp.cleanup()

    def request(self, method, path, payload=None, *, key=None, headers=None, raw=None):
        data = None
        all_headers = {"Authorization": f"Bearer {self.api_key if key is None else key}"}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            all_headers["Content-Type"] = "application/json"
        if raw is not None:
            data = raw
            all_headers["Content-Type"] = "application/json"
        all_headers.update(headers or {})
        req = Request(self.base_url + path, data=data, headers=all_headers, method=method)
        try:
            with urlopen(req, timeout=5) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def raw_response(self, method, path, headers=None):
        req = Request(self.base_url + path, headers=headers or {}, method=method)
        try:
            with urlopen(req, timeout=5) as response:
                return response.status, dict(response.headers), response.read()
        except HTTPError as exc:
            return exc.code, dict(exc.headers), exc.read()

    def test_health_catalog_patients_and_schedules(self):
        status, health = self.request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(health["status"], "ok")
        self.assertEqual(health["schema_version"], 1)

        status, meds = self.request("GET", "/api/medications")
        self.assertEqual(status, 200)
        self.assertEqual(len(meds), 4)

        status, patients = self.request("GET", "/api/patients")
        self.assertEqual(status, 200)
        self.assertEqual(patients[0]["caregivers"][0]["full_name"], "Mehmet Yılmaz")
        patient_id = patients[0]["id"]

        status, schedules = self.request(
            "GET", f"/api/patients/{patient_id}/schedules"
        )
        self.assertEqual(status, 200)
        self.assertEqual(len(schedules), 4)
        self.assertEqual(
            schedules[0]["medication"]["name"], "Ağrıkes 500 mg Tablet"
        )

    def test_analyze_match_record_intake_and_report(self):
        _, meds = self.request("GET", "/api/medications")
        agrikes = next(m for m in meds if m["name"] == "Ağrıkes 500 mg Tablet")
        patient = self.request("GET", "/api/patients")[1][0]

        status, analysis = self.request(
            "POST",
            "/api/analyze",
            {
                "patient_id": patient["id"],
                "text": "Ağrıkes 500 mg Tablet",
                "expected_medication_id": agrikes["id"],
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(analysis["decision"], "match")
        self.assertTrue(analysis["approval_allowed"])
        self.assertIsNotNone(analysis["event_id"])

        status, intake = self.request(
            "POST",
            "/api/intakes",
            {
                "patient_id": patient["id"],
                "analysis_event_id": analysis["event_id"],
                "confirmed_by_user": True,
                "scheduled_for": "2026-01-02T08:00:00Z",
            },
        )
        self.assertEqual(status, 201)
        self.assertEqual(intake["intake"]["status"], "taken")
        self.assertEqual(intake["intake"]["medication_id"], agrikes["id"])

        status, summary = self.request(
            "GET",
            f"/api/patients/{patient['id']}/summary?start_date=2026-01-02&end_date=2026-01-02",
        )
        self.assertEqual(status, 200)
        self.assertEqual(summary["by_status"]["taken"], 1)
        self.assertGreater(summary["by_status"]["missed"], 0)
        self.assertLess(summary["adherence_rate"], 1.0)

    def test_duplicate_dose_returns_409(self):
        _, meds = self.request("GET", "/api/medications")
        agrikes = next(m for m in meds if m["name"] == "Ağrıkes 500 mg Tablet")
        patient = self.request("GET", "/api/patients")[1][0]
        body = {
            "patient_id": patient["id"],
            "medication_id": agrikes["id"],
            "confirmed_by_user": True,
            "scheduled_for": "2026-01-02T08:00:00Z",
        }
        status, _ = self.request("POST", "/api/intakes", body)
        self.assertEqual(status, 201)

        status, error = self.request("POST", "/api/intakes", body)
        self.assertEqual(status, 409)
        self.assertEqual(error["code"], "duplicate_dose")

    def test_mismatch_creates_alert_and_intake_rules_are_enforced(self):
        _, meds = self.request("GET", "/api/medications")
        agrikes = next(m for m in meds if m["name"] == "Ağrıkes 500 mg Tablet")
        patient = self.request("GET", "/api/patients")[1][0]

        status, analysis = self.request(
            "POST",
            "/api/analyze",
            {
                "patient_id": patient["id"],
                "text": "ŞekerDenge 10 mg Tablet",
                "expected_medication_id": agrikes["id"],
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(analysis["decision"], "mismatch")
        self.assertIsNotNone(analysis["alert_id"])

        status, alerts = self.request("GET", f"/api/patients/{patient['id']}/alerts")
        self.assertEqual(status, 200)
        self.assertEqual(alerts[0]["alert_type"], "wrong_medication")
        self.assertIn("Yanlış ilaç uyarısı", alerts[0]["message_tr"])

        status, error = self.request(
            "POST",
            "/api/intakes",
            {
                "patient_id": patient["id"],
                "analysis_event_id": analysis["event_id"],
                "confirmed_by_user": True,
            },
        )
        self.assertEqual(status, 400)
        self.assertIn("approved match", error["error"])

        status, error = self.request(
            "POST", "/api/intakes", {"patient_id": patient["id"], "status": "taken", "confirmed_by_user": False}
        )
        self.assertEqual(status, 400)
        self.assertIn("confirmed by the user", error["error"])

    def test_taken_intake_needs_explicit_confirmation(self):
        patient = self.request("GET", "/api/patients")[1][0]
        for extra in ({}, {"confirmed_by_user": "false"}):
            status, error = self.request(
                "POST", "/api/intakes", {"patient_id": patient["id"], **extra}
            )
            self.assertEqual(status, 400)
            self.assertIn("confirmed by the user", error["error"])

    def test_validation_and_not_found(self):
        status, error = self.request("GET", "/api/patients/999")
        self.assertEqual(status, 403)
        self.assertEqual(error["code"], "forbidden")

        status, error = self.request("GET", "/api/patients/abc")
        self.assertEqual(status, 400)
        self.assertEqual(error["code"], "invalid_request")

        status, error = self.request("POST", "/api/analyze", {})
        self.assertEqual(status, 400)
        self.assertIn("Provide at least one", error["error"])

        status, error = self.request(
            "POST", "/api/analyze", {"image_base64": "not base64"}
        )
        self.assertEqual(status, 400)
        self.assertIn("image_base64", error["error"])

    def test_health_is_public_and_hides_database_path(self):
        status, _, body = self.raw_response("GET", "/api/health")
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertEqual(set(payload), {"status", "schema_version"})
        self.assertNotIn(self._tmp.name, body.decode("utf-8"))

    def test_requests_without_a_valid_key_are_rejected(self):
        status, headers, body = self.raw_response("GET", "/api/medications")
        self.assertEqual(status, 401)
        self.assertEqual(json.loads(body)["code"], "unauthorized")
        self.assertIn("WWW-Authenticate", headers)

        status, error = self.request("GET", "/api/medications", key="wrong-key")
        self.assertEqual(status, 401)
        self.assertEqual(error["code"], "unauthorized")

        status, error = self.request("POST", "/api/analyze", {"text": "x"}, key="wrong")
        self.assertEqual(status, 401)
        self.assertEqual(error["code"], "unauthorized")

    def test_revoked_key_stops_working(self):
        key_id = ApiKeyRepository(self.db).list_all()[0]["id"]
        self.assertTrue(ApiKeyRepository(self.db).revoke(key_id))
        status, error = self.request("GET", "/api/medications")
        self.assertEqual(status, 401)
        self.assertEqual(error["code"], "unauthorized")

    def test_bearer_scheme_is_case_insensitive_and_keys_are_stored_hashed(self):
        status, _, _ = self.raw_response(
            "GET",
            "/api/medications",
            headers={"Authorization": f"bearer {self.api_key}"},
        )
        self.assertEqual(status, 200)
        with self.db.connect() as conn:
            stored = [row["key_hash"] for row in conn.execute("SELECT key_hash FROM api_keys")]
        self.assertNotIn(self.api_key, stored)
        self.assertIn(hashlib.sha256(self.api_key.encode("utf-8")).hexdigest(), stored)

    def test_key_is_limited_to_its_patient(self):
        other = self.other_patient_id
        status, error = self.request("GET", f"/api/patients/{other}")
        self.assertEqual(status, 403)
        self.assertEqual(error["code"], "forbidden")

        status, error = self.request("GET", f"/api/patients/{other}/summary")
        self.assertEqual(status, 403)

        status, error = self.request("GET", f"/api/alerts?patient_id={other}")
        self.assertEqual(status, 403)

        status, error = self.request(
            "POST", "/api/analyze", {"patient_id": other, "text": "Ağrıkes 500 mg Tablet"}
        )
        self.assertEqual(status, 403)

        status, error = self.request(
            "POST", "/api/intakes", {"patient_id": other, "confirmed_by_user": True}
        )
        self.assertEqual(status, 403)

        status, patients = self.request("GET", "/api/patients")
        self.assertEqual(status, 200)
        self.assertEqual([patient["id"] for patient in patients], [self.patient_id])

        status, analysis = self.request(
            "POST", "/api/analyze", {"text": "ŞekerDenge 10 mg Tablet"}
        )
        self.assertEqual(status, 200)
        event = AnalysisRepository(self.db).get(analysis["event_id"])
        self.assertEqual(event["patient_id"], self.patient_id)

    def test_wrong_json_types_are_400_without_internal_details(self):
        patient_id = self.patient_id
        cases = [
            ("POST", "/api/analyze", {"text": ["x"]}),
            ("POST", "/api/analyze", {"text": "Ağrıkes", "barcode": 123}),
            ("POST", "/api/analyze", {"text": "Ağrıkes", "patient_id": "1"}),
            ("POST", "/api/analyze", {"text": "Ağrıkes", "patient_id": True}),
            ("POST", "/api/analyze", {"text": "Ağrıkes", "expected_medication_id": [1]}),
            ("POST", "/api/analyze", {"text": "Ağrıkes", "ocr_confidence": "high"}),
            ("POST", "/api/analyze", {"text": "Ağrıkes", "ocr_confidence": True}),
            ("POST", "/api/analyze", {"text": "Ağrıkes", "record": "no"}),
            ("POST", "/api/analyze", {"text": "Ağrıkes", "also_due_medication_ids": "2"}),
            ("POST", "/api/analyze", {"text": "Ağrıkes", "also_due_medication_ids": [True]}),
            ("POST", "/api/intakes", {"patient_id": [patient_id]}),
            ("POST", "/api/intakes", {"patient_id": patient_id, "medication_id": ["1"]}),
            ("POST", "/api/intakes", {"patient_id": patient_id, "schedule_id": "1"}),
            ("POST", "/api/intakes", {"patient_id": patient_id, "analysis_event_id": {}}),
            ("POST", "/api/intakes", {"patient_id": patient_id, "status": 1}),
            ("POST", "/api/intakes", {"patient_id": patient_id, "notes": 5}),
            ("POST", "/api/intakes", {"patient_id": patient_id, "scheduled_for": 20}),
            ("GET", f"/api/patients/{patient_id}/alerts?limit=abc", None),
            ("GET", f"/api/patients/{patient_id}/alerts?limit=1.5", None),
        ]
        for method, path, payload in cases:
            with self.subTest(method=method, path=path, payload=payload):
                status, error = self.request(method, path, payload)
                self.assertEqual(status, 400)
                self.assertEqual(error["code"], "invalid_request")
                self.assertIsInstance(error["error"], str)

    def test_non_object_json_body_is_400(self):
        status, error = self.request("POST", "/api/analyze", raw=b"[1, 2]")
        self.assertEqual(status, 400)
        self.assertEqual(error["code"], "invalid_request")

    def test_nan_and_infinity_confidence_are_rejected(self):
        for raw in (
            b'{"text": "Agrikes", "ocr_confidence": NaN}',
            b'{"text": "Agrikes", "ocr_confidence": Infinity}',
        ):
            with self.subTest(raw=raw):
                status, error = self.request("POST", "/api/analyze", raw=raw)
                self.assertEqual(status, 400)
                self.assertEqual(error["code"], "invalid_request")

    def test_limit_must_be_between_1_and_500(self):
        path = f"/api/patients/{self.patient_id}/intakes"
        for value in ("-1", "0", "501", "abc"):
            with self.subTest(limit=value):
                status, error = self.request("GET", f"{path}?limit={value}")
                self.assertEqual(status, 400)
                self.assertEqual(error["code"], "invalid_request")

        status, error = self.request("GET", "/api/alerts?limit=-1")
        self.assertEqual(status, 400)

        status, intakes = self.request("GET", f"{path}?limit=500")
        self.assertEqual(status, 200)

    def test_unexpected_errors_return_generic_message(self):
        with mock.patch(
            "medassist.api_server.IntakeRepository.list_for_patient",
            side_effect=RuntimeError("secret /var/lib/medassist/api.db"),
        ), mock.patch("medassist.api_server.logger"):
            status, error = self.request(
                "GET", f"/api/patients/{self.patient_id}/intakes"
            )
        self.assertEqual(status, 500)
        self.assertEqual(error, {"error": "Internal server error", "code": "internal_error"})

    def test_cors_is_limited_to_allowed_origins(self):
        self.server.allowed_origins = frozenset({"https://app.example"})
        _, headers, _ = self.raw_response(
            "GET", "/api/health", headers={"Origin": "https://evil.example"}
        )
        self.assertNotIn("Access-Control-Allow-Origin", headers)

        _, headers, _ = self.raw_response(
            "GET", "/api/health", headers={"Origin": "https://app.example"}
        )
        self.assertEqual(headers["Access-Control-Allow-Origin"], "https://app.example")

        status, headers, _ = self.raw_response(
            "OPTIONS", "/api/medications", headers={"Origin": "https://app.example"}
        )
        self.assertEqual(status, 204)
        self.assertIn("Authorization", headers["Access-Control-Allow-Headers"])

    def test_analysis_stores_image_hash_not_temp_path(self):
        image = b"not-really-a-jpeg"
        status, analysis = self.request(
            "POST",
            "/api/analyze",
            {
                "patient_id": self.patient_id,
                "text": "Ağrıkes 500 mg Tablet",
                "image_base64": base64.b64encode(image).decode("ascii"),
            },
        )
        self.assertEqual(status, 200)
        expected = hashlib.sha256(image).hexdigest()
        self.assertEqual(analysis["image_ref"], expected)
        event = AnalysisRepository(self.db).get(analysis["event_id"])
        self.assertEqual(event["image_ref"], expected)

    @unittest.skipUnless(
        "also_due_medication_ids"
        in {field.name for field in dataclasses.fields(AnalysisRequest)},
        "needs also_due_medication_ids on AnalysisRequest (analyzer change)",
    )
    def test_also_due_medication_ids_reach_the_analyzer(self):
        captured = {}
        original = AnalysisService.analyze

        def spy(service, request, **kwargs):
            captured["request"] = request
            return original(service, request, **kwargs)

        with mock.patch.object(AnalysisService, "analyze", spy):
            status, _ = self.request(
                "POST",
                "/api/analyze",
                {"text": "Ağrıkes 500 mg Tablet", "also_due_medication_ids": [2]},
            )
        self.assertEqual(status, 200)
        self.assertEqual(captured["request"].also_due_medication_ids, (2,))

    def test_port_is_not_shared_between_servers(self):
        self.assertEqual(MedAssistApiServer.allow_reuse_address, os.name != "nt")
        with self.assertRaises(OSError):
            create_server(self.db, host="127.0.0.1", port=self.server.server_port)

    def test_https_server_serves_over_tls(self):
        tmp = Path(self._tmp.name)
        cert = tmp / "cert.pem"
        key = tmp / "key.pem"
        try:
            subprocess.run(
                [
                    "openssl", "req", "-x509", "-newkey", "ec",
                    "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
                    "-keyout", str(key), "-out", str(cert), "-days", "1",
                    "-subj", "/CN=localhost",
                ],
                check=True,
                capture_output=True,
            )
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("openssl is not available")
        server = create_server(
            self.db, host="127.0.0.1", port=0, tls_cert=str(cert), tls_key=str(key)
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            context = ssl.create_default_context(cafile=str(cert))
            context.check_hostname = False
            req = Request(
                f"https://127.0.0.1:{server.server_port}/api/health",
            )
            with urlopen(req, timeout=5, context=context) as response:
                self.assertEqual(response.status, 200)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
