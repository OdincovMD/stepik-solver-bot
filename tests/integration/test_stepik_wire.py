"""Offline wire-contract tests: real Stepik client, solver and durable runner together.

Fixtures follow Stepik's public Android model definitions, not account captures.
No sockets, credentials or generated code execution are used.
"""
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from stepik_solver.application.solving import run
from stepik_solver.infrastructure.journal import load_state
from stepik_solver.integrations.stepik import Stepik
from tests.support.transports import NOW, ChatTransport, StepikTransport, offline_solver


class WireTests(unittest.TestCase):
    def test_selected_step_reads_still_refresh_structure_and_progress(self):
        remote = StepikTransport()
        api = Stepik("id", "secret", session=remote)
        api.identity()
        selected = list(api.steps(api.courses(), step_ids={2, 4}))
        self.assertEqual([step["id"] for step, course in selected], [2, 4])
        self.assertTrue(all(step["progress"]["is_passed"] is False for step, course in selected))
        self.assertIn(("GET", "sections"), remote.calls)
        self.assertIn(("GET", "units"), remote.calls)
        self.assertIn(("GET", "lessons"), remote.calls)

    def test_selected_cached_step_cannot_bypass_a_new_exam_restriction(self):
        class Exam(StepikTransport):
            def request(self, method, url, **kwargs):
                response = super().request(method, url, **kwargs)
                if url.endswith("/sections"):
                    response.data["sections"][0]["is_exam"] = True
                return response
        remote = Exam()
        api = Stepik("id", "secret", session=remote)
        api.identity()
        self.assertEqual(list(api.steps(api.courses(), step_ids={1})), [])
        self.assertEqual(remote.sent, {})

    def test_existing_attempt_is_get_only_and_checks_identity(self):
        class ChangedAttempt(StepikTransport):
            change = {}
            def request(self, method, url, **kwargs):
                response = super().request(method, url, **kwargs)
                if "/api/attempts/" in url:
                    response.data["attempts"][0].update(self.change)
                return response
        from stepik_solver.integrations.stepik import APIError
        remote = ChangedAttempt()
        api = Stepik("id", "secret", session=remote)
        api.identity()
        self.assertEqual(api.existing_attempt(10, 1)["id"], 10)
        for change in ({"user": 99}, {"step": 2}, {"id": 20}):
            remote.change = change
            with self.subTest(change=change), self.assertRaisesRegex(APIError, "attempt_identity"):
                api.existing_attempt(10, 1)
        self.assertTrue(all(method == "GET" for method, path in remote.calls))

    def test_correct_verdict_with_wrong_attempt_owner_is_not_counted_or_compensated(self):
        class ChangedOwner(StepikTransport):
            def request(self, method, url, **kwargs):
                response = super().request(method, url, **kwargs)
                if "/api/attempts/" in url:
                    response.data["attempts"][0]["user"] = 99
                return response
        remote, local = ChangedOwner(), ChatTransport()
        with tempfile.TemporaryDirectory() as folder, patch("stepik_solver.application.solving.utcnow", return_value=NOW), patch("sys.stdout", new_callable=io.StringIO):
            path = Path(folder) / "progress.json"
            result = run(Stepik("id", "secret", session=remote), offline_solver(local, folder), path,
                         target=2, dry_run=False, expected_user=42, canary=True, check_model=True)
            self.assertEqual(result, 0)
            self.assertEqual(len(remote.sent), 1)
            self.assertEqual(load_state(path)["solved"], {})
            report = json.loads((path.parent / "reports/latest.json").read_text())
            self.assertEqual(report["stop_reason"], "unresolved_submission")

    def test_all_supported_wire_formats_and_idempotent_restart(self):
        remote, local = StepikTransport(), ChatTransport()
        api = Stepik("offline-id", "OFFLINE-CLIENT-SECRET", session=remote)
        with tempfile.TemporaryDirectory() as folder, patch("stepik_solver.application.solving.utcnow", return_value=NOW), patch("sys.stdout", new_callable=io.StringIO) as output:
            solver = offline_solver(local, folder)
            path = Path(folder) / "progress.json"
            self.assertEqual(run(api, solver, path, target=7, dry_run=False, expected_user=42, check_model=True), 7)
            state = load_state(path)
            self.assertEqual(len(state["solved"]), 7)
            self.assertEqual(local.generations, 7)
            self.assertEqual(run(api, solver, path, target=7, dry_run=False, expected_user=42, check_model=True), 7)
            self.assertEqual(len(remote.sent), 7)
            report = (path.parent / "reports/latest.json").read_text()
            for text in (report, path.read_text(), output.getvalue()):
                self.assertNotIn("OFFLINE-CLIENT-SECRET", text)
                self.assertNotIn("OFFLINE-TOKEN-SECRET", text)

    def test_inventory_calls_no_attempts_submissions_or_model(self):
        remote, local = StepikTransport(), ChatTransport()
        with tempfile.TemporaryDirectory() as folder, patch("stepik_solver.application.solving.utcnow", return_value=NOW), patch("sys.stdout", new_callable=io.StringIO):
            path = Path(folder) / "progress.json"
            run(Stepik("id", "secret", session=remote), offline_solver(local, folder), path)
            self.assertTrue(all(method == "GET" for method, _ in remote.calls))
            self.assertEqual(local.generations, 0)
            self.assertFalse(path.exists())
            self.assertEqual(json.loads((path.parent / "reports/latest-dry-run.json").read_text())["candidates"], 7)
            report = json.loads((path.parent / "reports/latest-dry-run.json").read_text())
            self.assertTrue(report["inventory_complete"])
            self.assertEqual(len(report["api_samples"]), 7)


if __name__ == "__main__":
    unittest.main()
