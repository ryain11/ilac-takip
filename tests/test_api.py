import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from medassist.api_server import create_server
from medassist.db.database import Database
from medassist.seed import seed_sample_data


class ApiTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "api.db", synchronous="OFF")
        self.db.initialize()
        seed_sample_data(self.db)
        self.server = create_server(self.db, host="127.0.0.1", port=0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self._tmp.cleanup()

    def request(self, method, path, payload=None):
        data = None
        headers = {}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = Request(self.base_url + path, data=data, headers=headers, method=method)
        try:
            with urlopen(req, timeout=5) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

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
        self.assertEqual(status, 404)
        self.assertIn("Patient not found", error["error"])

        status, error = self.request("POST", "/api/analyze", {})
        self.assertEqual(status, 400)
        self.assertIn("Provide at least one", error["error"])

        status, error = self.request(
            "POST", "/api/analyze", {"image_base64": "not base64"}
        )
        self.assertEqual(status, 400)
        self.assertIn("image_base64", error["error"])


if __name__ == "__main__":
    unittest.main()
