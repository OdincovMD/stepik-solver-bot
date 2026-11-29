"""Daily orchestration contracts; all accounts, verdicts and workers are offline."""
import io
import json
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from bot import daily_authorized, run
from daily import authorize, owned_course_order, read_plan, run_daily
from storage import load_state, save_state
from test_bot import FakeApi, FakeSolver, NOW


class Model:
    def preflight(self):
        return {"digest": "model"}


class ProofApi(FakeApi):
    def existing_attempt(self, aid, sid):
        if aid != sid * 10:
            raise ValueError("wrong_attempt")
        return {"id": aid, "user": 42, "step": sid}


class DailyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path, self.plan_path = self.root / "progress.json", self.root / "daily-plan.json"
        for ctx in (patch("bot.utcnow", return_value=NOW), patch("daily.utcnow", return_value=NOW),
                    patch("sys.stdout", new_callable=io.StringIO)):
            ctx.start(); self.addCleanup(ctx.stop)

    def prepare(self):
        api = ProofApi(["correct"] * 8)
        run(api, FakeSolver(), self.path, target=4, dry_run=False, expected_user=42,
            canary=True, model_digest="model", task_types={"choice"})
        run(api, FakeSolver(), self.path, target=4, dry_run=False, expected_user=42,
            trial=True, model_digest="model", task_types={"choice"})
        return api

    def authorize(self, api):
        return authorize(api, Model(), self.path, self.plan_path, 42, 4, {"choice"}, [5])

    def test_authorization_requires_a_real_target_and_does_not_fake_visual_review(self):
        api = self.prepare()
        with self.assertRaisesRegex(ValueError, "verified_native_daily_target"):
            authorize(api, Model(), self.path, self.plan_path, 42, 5, {"choice"}, [5])
        self.assertFalse(self.plan_path.exists())
        self.authorize(api)
        state = load_state(self.path)
        self.assertFalse(state["canary"].get("user_verified", False))
        self.assertTrue(daily_authorized(state, 42, "model", 4, {"choice"}))
        self.assertFalse(daily_authorized(state, 42, "other", 4, {"choice"}))
        self.assertFalse(daily_authorized(state, 42, "model", 5, {"choice"}))
        self.assertFalse(daily_authorized(state, 42, "model", 4, {"matching"}))
        self.assertEqual(self.plan_path.stat().st_mode & 0o777, 0o600)

    def test_authorization_rechecks_live_score_progress_and_ownership(self):
        api = self.prepare()
        api.rows[40]["score"] = "0.5"
        with self.assertRaisesRegex(ValueError, "daily_proof_verdict_changed"):
            self.authorize(api)
        self.assertFalse(self.plan_path.exists())
        api.rows[40]["score"] = "1"
        api.progress_delay = True
        with self.assertRaisesRegex(ValueError, "daily_proof_progress_changed"):
            self.authorize(api)

    def test_course_order_cannot_introduce_unowned_courses(self):
        self.assertEqual(owned_course_order([5, 6, 5, 7], [99, 6, 6]), [6, 5, 7])

    def test_authorization_rejects_changed_server_time(self):
        api = self.prepare()
        api.rows[40]["time"] = (NOW + timedelta(seconds=1)).isoformat()
        with self.assertRaisesRegex(ValueError, "daily_proof_verdict_changed"):
            self.authorize(api)
        self.assertFalse(self.plan_path.exists())

    def test_incomplete_audit_is_reported_as_retryable_error_not_exhaustion(self):
        api = self.prepare(); self.authorize(api)
        next_day = NOW + timedelta(days=1)
        calls = []
        def child(args, timeout):
            calls.append(args)
            if "--dry-run" in args:
                save_state(self.root / "reports/latest-dry-run.json", {
                    "inventory_complete": False, "stop_reason": "unresolved_read_errors",
                    "read_error_reasons": {"read_failed": 1}, "expected_exclusion_reasons": {"exam": 1}})
                return 3
            return 0
        with patch("bot.utcnow", return_value=next_day), patch("daily.utcnow", return_value=next_day):
            result = run_daily(api, Model(), self.path, read_plan(self.plan_path), 42, 4, child=child)
        self.assertEqual(result, 3)
        self.assertFalse(any("--submit" in args for args in calls))
        report = json.loads((self.root / "reports/daily-latest.json").read_text())
        self.assertEqual(report["stop_reason"], "incomplete_course_audits")
        self.assertEqual(report["courses"][0]["read_error_reasons"], {"read_failed": 1})

    def test_restart_after_target_only_reconciles_and_does_not_send(self):
        api = self.prepare(); self.authorize(api)
        calls = []
        def child(args, timeout):
            calls.append(args); return 0
        result = run_daily(api, Model(), self.path, read_plan(self.plan_path), 42, 4, child=child)
        self.assertEqual(result, 0)
        self.assertEqual(calls, [["--reconcile"]])
        self.assertEqual(len(api.sent), 4)

    def test_profile_change_and_uncertain_submission_stop_before_any_new_attempt(self):
        api = self.prepare(); self.authorize(api)
        plan = read_plan(self.plan_path)
        class ChangedModel:
            def preflight(self): return {"digest": "different"}
        calls = []
        result = run_daily(api, ChangedModel(), self.path, plan, 42, 4,
                           child=lambda args, timeout: calls.append(args) or 0)
        self.assertEqual(result, 3)
        self.assertEqual(calls, [])
        state = load_state(self.path)
        state["jobs"]["99"] = {"phase": "sending"}
        save_state(self.path, state)
        result = run_daily(api, Model(), self.path, plan, 42, 4,
                           child=lambda args, timeout: calls.append(args) or 3)
        self.assertEqual(result, 3)
        self.assertEqual(calls, [["--reconcile"]])

    def test_daily_rotates_to_another_owned_course_only_after_its_complete_audit(self):
        api = self.prepare(); self.authorize(api)
        api.courses = lambda: [{"id": 5}, {"id": 6}]
        next_day = NOW + timedelta(days=1)
        calls = []
        def child(args, timeout):
            calls.append(args)
            if args == ["--reconcile"]:
                return 0
            cid = int(args[args.index("--course-id") + 1])
            if "--dry-run" in args:
                report = {"account": 42, "audit_version": 1, "inventory_complete": cid == 6,
                    "account_inventory_complete": False, "audit_scope": {"kind": "courses", "course_ids": [cid]},
                    "course_list": [{"id": cid}], "read_errors": [] if cid == 6 else [{"reason": "read_failed"}],
                    "finished_at": next_day.isoformat(), "candidate_types": {"choice": 4},
                    "stop_reason": "inventory_exhausted" if cid == 6 else "unresolved_read_errors"}
                save_state(self.root / "reports/latest-dry-run.json", report)
                return 0 if cid == 6 else 3
            fresh = ProofApi(["correct"] * 8)
            fresh.courses = api.courses
            fresh.server_time = next_day.isoformat()
            run(fresh, FakeSolver(), self.path, target=4, dry_run=False, expected_user=42,
                require_trial=True, model_digest="model", course_ids=[cid], task_types={"choice"})
            return 0
        with patch("bot.utcnow", return_value=next_day), patch("daily.utcnow", return_value=next_day):
            result = run_daily(api, Model(), self.path, read_plan(self.plan_path), 42, 4, child=child)
        self.assertEqual(result, 0)
        submitted = [args for args in calls if "--submit" in args]
        self.assertEqual(len(submitted), 1)
        self.assertIn("6", submitted[0])
        report = json.loads((self.root / "reports/daily-latest.json").read_text())
        self.assertEqual(report["accepted"], 4)
        self.assertFalse(report["courses"][0]["audit_complete"])
        self.assertTrue(report["courses"][1]["audit_complete"])


if __name__ == "__main__":
    unittest.main()
