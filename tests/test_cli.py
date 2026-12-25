import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

from medassist.cli import main


class CliTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self._tmp.name) / "cli.db")
        self._old_sync = os.environ.get("MEDASSIST_SQLITE_SYNCHRONOUS")
        os.environ["MEDASSIST_SQLITE_SYNCHRONOUS"] = "OFF"

    def tearDown(self):
        if self._old_sync is None:
            os.environ.pop("MEDASSIST_SQLITE_SYNCHRONOUS", None)
        else:
            os.environ["MEDASSIST_SQLITE_SYNCHRONOUS"] = self._old_sync
        self._tmp.cleanup()

    def run_cli(self, *args):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = main(["--db", self.db_path, *args])
        return code, stdout.getvalue(), stderr.getvalue()

    def test_init_seed_analyze_report_flow(self):
        code, out, _ = self.run_cli("init-db", "--seed")
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertTrue(payload["initialized"])
        self.assertEqual(payload["seed"]["medications"], 4)

        code, out, _ = self.run_cli("list-medications")
        self.assertEqual(code, 0)
        medications = json.loads(out)
        self.assertEqual(len(medications), 4)
        agrikes_id = next(
            med["id"] for med in medications if med["name"] == "Ağrıkes 500 mg Tablet"
        )

        code, out, _ = self.run_cli("list-patients", "--include-caregivers")
        self.assertEqual(code, 0)
        patients = json.loads(out)
        patient_id = patients[0]["id"]
        self.assertEqual(patients[0]["caregivers"][0]["full_name"], "Mehmet Yılmaz")

        code, out, _ = self.run_cli(
            "analyze",
            "--patient-id",
            str(patient_id),
            "--text",
            "Ağrıkes 500 mg Tablet",
            "--expected-medication-id",
            str(agrikes_id),
        )
        self.assertEqual(code, 0)
        analysis = json.loads(out)
        self.assertEqual(analysis["decision"], "match")
        self.assertTrue(analysis["approval_allowed"])
        self.assertIsNotNone(analysis["event_id"])
        event_id = analysis["event_id"]

        code, out, _ = self.run_cli(
            "record-intake",
            "--patient-id",
            str(patient_id),
            "--analysis-id",
            str(event_id),
            "--scheduled-for",
            "2026-01-02T08:00:00Z",
        )
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["status"], "taken")

        code, out, _ = self.run_cli(
            "report",
            "--patient-id",
            str(patient_id),
            "--start-date",
            "2026-01-02",
            "--end-date",
            "2026-01-02",
        )
        self.assertEqual(code, 0)
        report = json.loads(out)
        self.assertEqual(report["by_status"]["taken"], 1)
        self.assertGreater(report["by_status"]["missed"], 0)
        self.assertLess(report["adherence_rate"], 1.0)

    def test_mismatch_cli_creates_alert(self):
        self.run_cli("init-db", "--seed")
        code, out, _ = self.run_cli(
            "analyze",
            "--patient-id",
            "1",
            "--text",
            "ŞekerDenge 10 mg Tablet",
            "--expected-medication-id",
            "1",
        )
        self.assertEqual(code, 0)
        analysis = json.loads(out)
        self.assertEqual(analysis["decision"], "mismatch")
        self.assertFalse(analysis["approval_allowed"])
        self.assertIsNotNone(analysis["alert_id"])

        code, out, _ = self.run_cli("list-alerts", "--patient-id", "1")
        self.assertEqual(code, 0)
        alerts = json.loads(out)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["alert_type"], "wrong_medication")

    def test_uninitialized_database_returns_error(self):
        code, out, err = self.run_cli("list-medications")
        self.assertEqual(code, 2)
        self.assertIn("init-db", err)

    def test_unconfirmed_taken_intake_is_rejected(self):
        self.run_cli("init-db", "--seed")
        code, out, err = self.run_cli(
            "record-intake", "--patient-id", "1", "--unconfirmed"
        )
        self.assertEqual(code, 2)
        self.assertIn("confirmed by the user", err)

    def test_corrupt_database_returns_error_instead_of_crashing(self):
        Path(self.db_path).write_bytes(b"not a sqlite database" * 100)
        code, out, err = self.run_cli("list-medications")
        self.assertEqual(code, 2)
        self.assertIn("Error:", err)

    def test_redirected_output_is_utf8_even_with_legacy_code_page(self):
        self.run_cli("init-db", "--seed")
        stdout_bytes = io.BytesIO()
        legacy_stdout = io.TextIOWrapper(
            stdout_bytes, encoding="cp1254", write_through=True
        )
        with contextlib.redirect_stdout(legacy_stdout):
            code = main(["--db", self.db_path, "list-medications"])
        legacy_stdout.flush()
        self.assertEqual(code, 0)
        medications = json.loads(stdout_bytes.getvalue().decode("utf-8"))
        self.assertIn("Ağrıkes 500 mg Tablet", [med["name"] for med in medications])


if __name__ == "__main__":
    unittest.main()
