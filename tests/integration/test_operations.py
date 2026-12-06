"""Synthetic OAuth rotation, HTTP metrics and worker report wire contracts."""
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import requests

from stepik_solver.application.credentials import rotate
from stepik_solver.application.verification import verify
from stepik_solver.cli import bot
from stepik_solver.domain.reporting import summarize
from stepik_solver.infrastructure.config import read_env
from stepik_solver.infrastructure.journal import load_state, save_state, state_lock
from stepik_solver.infrastructure.reports import run_report_path
from stepik_solver.integrations.stepik import APIError, Stepik
from tests.support.fixtures import NOW, FakeApi, FakeSolver
from tests.support.transports import StepikTransport


class OperationsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.env = self.root / "stepik_solver.integrations.stepik.env"
        self.body = ("# retain settings\nSTEPIK_CLIENT_ID=OLD_CLIENT\nSTEPIK_CLIENT_SECRET=OLD_SECRET\n"
            "STEPIK_EXPECTED_USER_ID=42\nLLM_PROVIDER=groq\nLLM_MODEL=openai/gpt-oss-120b\n"
            "LLM_MAX_TOKENS=4096\nDAILY_TARGET=25\nSTATE_DIR=" + str(self.root / "state") + "\n")
        self.env.write_text(self.body); self.env.chmod(0o600)
        self.calls = []

    def factory(self, client, secret):
        self.calls.append((client, secret))
        return FakeApi()

    def test_rotation_preserves_profile_state_and_uses_new_pair_only(self):
        state_path = self.root / "state/progress.json"
        save_state(state_path, {"version": 2, "account": 42, "solved": {}, "attempted": {}, "jobs": {}})
        original = state_path.read_bytes()
        result = rotate(self.env, "NEW_CLIENT", "NEW_SECRET", self.factory)
        values = read_env(self.env)
        self.assertTrue(result["account_matches"])
        self.assertEqual(result["old_application_revocation"], "owner_action_required")
        self.assertEqual(values["DAILY_TARGET"], "25")
        self.assertEqual(values["LLM_MODEL"], "openai/gpt-oss-120b")
        self.assertIn("# retain settings", self.env.read_text())
        self.assertEqual(values["STEPIK_CLIENT_ID"], "NEW_CLIENT")
        self.assertEqual(values["STEPIK_CLIENT_SECRET"], "NEW_SECRET")
        self.assertEqual(self.calls, [("NEW_CLIENT", "NEW_SECRET")])
        self.assertEqual(state_path.read_bytes(), original)
        self.assertEqual(self.env.stat().st_mode & 0o777, 0o600)
        receipt = (self.root / "state/oauth-rotation.json").read_text()
        for value in ["OLD_CLIENT", "OLD_SECRET", "NEW_CLIENT", "NEW_SECRET"]:
            self.assertNotIn(value, receipt)

    def test_rejected_or_wrong_account_pair_leaves_original_untouched(self):
        def rejected(client, secret): raise APIError("oauth", 401)
        class Wrong(FakeApi):
            def identity(self): return 99
        for factory in [rejected, lambda *a: Wrong()]:
            with self.assertRaises((APIError, ValueError)):
                rotate(self.env, "NEW_CLIENT", "NEW_SECRET", factory)
            self.assertEqual(self.env.read_text(), self.body)
        with self.assertRaisesRegex(ValueError, "new_oauth_application_required"):
            rotate(self.env, "OLD_CLIENT", "NEW_SECRET", self.factory)

    def test_active_writer_or_uncertain_post_blocks_rotation(self):
        root = self.root / "state"
        with state_lock(root / "daily-run"):
            with self.assertRaisesRegex(RuntimeError, "another_bot"):
                rotate(self.env, "NEW_CLIENT", "NEW_SECRET", self.factory)
        save_state(root / "progress.json", {"version": 2, "account": 42, "solved": {},
            "attempted": {}, "jobs": {"1": {"phase": "sending"}}})
        with self.assertRaisesRegex(ValueError, "reconcile_pending"):
            rotate(self.env, "NEW_CLIENT", "NEW_SECRET", self.factory)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.env.read_text(), self.body)

    def test_metrics_count_network_attempts_without_paths_tokens_or_bodies(self):
        wire = StepikTransport(); api = Stepik("PRIVATE_CLIENT", "PRIVATE_SECRET", session=wire)
        api.identity(); api.step(1)
        m = api.metrics_snapshot()
        self.assertEqual(m["http_requests"], len(wire.calls) + 1)  # token request is separate
        self.assertEqual(m["by_operation"]["oauth"]["calls"], 1)
        self.assertEqual(m["by_operation"]["GET:steps"]["calls"], 1)
        self.assertGreaterEqual(m["http_seconds"], 0)
        raw = json.dumps(m)
        for value in ["PRIVATE_CLIENT", "PRIVATE_SECRET", "OFFLINE-TOKEN-SECRET", "steps/1", "https://"]:
            self.assertNotIn(value, raw)
        original = wire.request
        with patch.object(wire, "request", side_effect=[requests.ConnectionError("PRIVATE"), original("GET", "https://stepik.org/api/stepics/1", headers={"Authorization": "Bearer OFFLINE-TOKEN-SECRET"}, allow_redirects=False)]), patch("stepik_solver.integrations.stepik.time.sleep"):
            api.identity()
        self.assertEqual(api.metrics_snapshot()["http_requests"], m["http_requests"] + 2)

    def test_cli_reconcile_publishes_its_own_complete_report(self):
        class Model(FakeSolver):
            def preflight(self): return {"digest": "test"}
        run_id = "1" * 32
        with patch.dict(os.environ, {}, clear=True), patch("sys.stdout", new_callable=io.StringIO), \
                patch("sys.argv", ["stepik_solver.application.solving.py", "--env-file", str(self.env), "--reconcile", "--run-id", run_id]), \
                patch("stepik_solver.cli.bot.Stepik", return_value=FakeApi()), patch("stepik_solver.cli.bot.configured_model", return_value=Model()), \
                patch("stepik_solver.application.solving.utcnow", return_value=NOW):
            self.assertEqual(bot.main(), 0)
        report = json.loads(run_report_path(self.root / "state", run_id).read_text())
        self.assertEqual(report["run_id"], run_id)
        self.assertEqual(report["mode"], "reconcile")
        self.assertEqual(report["account"], 42)
        self.assertEqual(report["stop_reason"], "reconciled")

    def test_scoped_courses_refresh_membership_without_unrelated_bodies(self):
        from tests.support.transports import Response
        wire = StepikTransport(); original = wire.request
        wanted = []
        def request(method, url, **kwargs):
            if url.endswith("/user-courses"):
                wanted.append("membership")
                return Response({"user-courses": [{"course": 5}, {"course": 6}], "meta": {"has_next": False}})
            if url.endswith("/courses"):
                wanted.append([v for k, v in kwargs["params"] if k == "ids[]"])
            return original(method, url, **kwargs)
        wire.request = request
        api = Stepik("CLIENT", "SECRET", session=wire)
        self.assertEqual([c["id"] for c in api.courses(course_ids=[5])], [5])
        self.assertEqual(wanted, ["membership", [5]])
        with self.assertRaisesRegex(ValueError, "selected_course_not_enrolled"):
            api.courses(course_ids=[99])
        self.assertEqual(wanted[-1], "membership")

    def test_day_summary_deduplicates_archives_and_flags_unknown_post_count(self):
        sent = {"attempt_id": 10, "sent_at": NOW.isoformat(), "submission_id": 11, "phase": "done"}
        state = {"solved": {"1": {"date": NOW.date().isoformat(), "verified": True}},
                 "jobs": {"1": sent}, "job_history": {"1": [dict(sent)]}}
        result = summarize(state, NOW.date().isoformat(), 25)
        self.assertEqual(result["post_intents"], 1)
        self.assertEqual(result["confirmed_submissions"], 1)
        self.assertTrue(result["submission_count_exact"])
        state["jobs"]["2"] = {"attempt_id": 20, "sent_at": NOW.isoformat(), "phase": "sending"}
        result = summarize(state, NOW.date().isoformat(), 25)
        self.assertEqual(result["post_intents"], 2)
        self.assertEqual(result["unresolved_count"], 1)
        self.assertFalse(result["submission_count_exact"])

    def test_read_only_live_verification_rejects_partial_score(self):
        from tests.support.fixtures import ProofApi
        api = ProofApi()
        path = self.root / "proof/progress.json"
        with patch("stepik_solver.application.solving.utcnow", return_value=NOW), patch("sys.stdout", new_callable=io.StringIO):
            bot.run(api, FakeSolver(), path, target=1, dry_run=False, expected_user=42,
                    canary=True, model_digest="test", task_types={"choice"})
        state = load_state(path)
        with patch("stepik_solver.application.verification.utcnow", return_value=NOW):
            self.assertEqual(verify(api, state, NOW.date().isoformat(), 42), 1)
            api.rows[10]["score"] = "0.5"
            with self.assertRaisesRegex(ValueError, "daily_live_verdict_mismatch"):
                verify(api, state, NOW.date().isoformat(), 42)
        self.assertTrue(api.read_only)
        self.assertEqual(len(api.sent), 1)

    def test_future_calendar_check_does_not_claim_a_run_or_contact_stepik(self):
        from types import SimpleNamespace

        from stepik_solver.cli import status as daily_status
        with patch("sys.argv", ["stepik_solver.cli.status.py", "--env-file", str(self.env), "--day", "2026-11-30", "--verify"]), \
                patch("stepik_solver.cli.status.utcnow", return_value=NOW), patch("stepik_solver.cli.status.Stepik") as api, \
                patch("stepik_solver.cli.status.subprocess.run", return_value=SimpleNamespace(stdout="ActiveState=active\n")), \
                patch("sys.stdout", new_callable=io.StringIO):
            self.assertEqual(daily_status.main(), 0)
        api.assert_not_called()
        result = json.loads((self.root / "state/reports/day-check-2026-11-30.json").read_text())
        self.assertEqual(result["calendar_status"], "not_yet_due")
        self.assertIsNone(result["shortfall"])


if __name__ == "__main__":
    unittest.main()
