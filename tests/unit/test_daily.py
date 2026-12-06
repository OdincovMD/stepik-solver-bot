from tests.support.fixtures import ProofApi

"""Daily orchestration contracts; all accounts, verdicts and workers are offline."""
import io
import json
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from stepik_solver.application.daily import (
    authorize,
    owned_course_order,
    read_plan,
    run_daily,
)
from stepik_solver.application.solving import run
from stepik_solver.domain.progress import daily_authorized
from stepik_solver.infrastructure.journal import load_state, save_state
from stepik_solver.infrastructure.reports import run_report_path
from tests.support.fixtures import NOW, FakeSolver


class Model:
    def preflight(self):
        return {"digest": "model"}




class DailyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path, self.plan_path = self.root / "progress.json", self.root / "daily-plan.json"
        for ctx in (patch("stepik_solver.application.solving.utcnow", return_value=NOW), patch("stepik_solver.application.daily.utcnow", return_value=NOW),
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

    def worker_report(self, args, body=None):
        from stepik_solver.application.daily import utcnow
        run_id = args[args.index("--run-id") + 1]
        mode = "dry_run" if "--dry-run" in args else "submit" if "--submit" in args else "reconcile"
        cid = int(args[args.index("--course-id") + 1]) if "--course-id" in args else None
        report = {"run_id": run_id, "account": 42, "mode": mode, "target": 4,
                  "utc_day": utcnow().date().isoformat(), "started_at": utcnow().isoformat(),
                  "finished_at": utcnow().isoformat(), "stop_reason": "reconciled",
                  "audit_scope": {"kind": "courses" if cid else "all", "course_ids": [cid] if cid else []}}
        report.update(body or {})
        save_state(run_report_path(self.root, run_id), report)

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
                self.worker_report(args, {
                    "inventory_complete": False, "stop_reason": "unresolved_read_errors",
                    "read_error_reasons": {"read_failed": 1}, "expected_exclusion_reasons": {"exam": 1}})
                return 3
            self.worker_report(args)
            return 0
        with patch("stepik_solver.application.solving.utcnow", return_value=next_day), patch("stepik_solver.application.daily.utcnow", return_value=next_day):
            result = run_daily(api, Model(), self.path, read_plan(self.plan_path), 42, 4, child=child)
        self.assertEqual(result, 3)
        self.assertFalse(any("--submit" in args for args in calls))
        report = json.loads((self.root / "reports/daily-latest.json").read_text())
        self.assertEqual(report["stop_reason"], "incomplete_course_audits")
        self.assertEqual(report["courses"][0]["read_error_reasons"], {"read_failed": 1})

    def test_default_worker_uses_installed_module_without_adjacent_scripts(self):
        import sys
        from types import SimpleNamespace
        api = self.prepare(); self.authorize(api)
        calls = []
        def process(args, timeout):
            calls.append(args)
            self.worker_report(args)
            return SimpleNamespace(returncode=0)
        with patch("stepik_solver.application.daily.subprocess.run", side_effect=process):
            result = run_daily(api, Model(), self.path, read_plan(self.plan_path), 42, 4)
        self.assertEqual(result, 0)
        self.assertEqual(calls[0][:5], [sys.executable, "-u", "-m", "stepik_solver", "bot"])
        self.assertIn("--reconcile", calls[0])
        self.assertFalse(any("--submit" in args for args in calls))

    def test_restart_after_target_only_reconciles_and_does_not_send(self):
        api = self.prepare(); self.authorize(api)
        calls = []
        def child(args, timeout):
            calls.append(args); self.worker_report(args); return 0
        result = run_daily(api, Model(), self.path, read_plan(self.plan_path), 42, 4, child=child)
        self.assertEqual(result, 0)
        self.assertEqual(len(calls), 1)
        self.assertIn("--reconcile", calls[0])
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
        self.assertEqual(len(calls), 1)
        self.assertIn("--reconcile", calls[0])

    def test_daily_rotates_to_another_owned_course_only_after_its_complete_audit(self):
        api = self.prepare(); self.authorize(api)
        api.courses = lambda: [{"id": 5}, {"id": 6}]
        next_day = NOW + timedelta(days=1)
        calls = []
        def child(args, timeout):
            calls.append(args)
            if "--reconcile" in args:
                self.worker_report(args)
                return 0
            cid = int(args[args.index("--course-id") + 1])
            if "--dry-run" in args:
                report = {"account": 42, "audit_version": 1, "inventory_complete": cid == 6,
                    "account_inventory_complete": False, "audit_scope": {"kind": "courses", "course_ids": [cid]},
                    "course_list": [{"id": cid}], "read_errors": [] if cid == 6 else [{"reason": "read_failed"}],
                    "finished_at": next_day.isoformat(), "candidate_types": {"choice": 4},
                    "stop_reason": "inventory_exhausted" if cid == 6 else "unresolved_read_errors"}
                self.worker_report(args, report)
                return 0 if cid == 6 else 3
            fresh = ProofApi(["correct"] * 8)
            fresh.courses = api.courses
            fresh.server_time = next_day.isoformat()
            run(fresh, FakeSolver(), self.path, target=4, dry_run=False, expected_user=42,
                require_trial=True, model_digest="model", course_ids=[cid], task_types={"choice"},
                run_id=args[args.index("--run-id") + 1])
            return 0
        with patch("stepik_solver.application.solving.utcnow", return_value=next_day), patch("stepik_solver.application.daily.utcnow", return_value=next_day):
            result = run_daily(api, Model(), self.path, read_plan(self.plan_path), 42, 4, child=child)
        self.assertEqual(result, 0)
        submitted = [args for args in calls if "--submit" in args]
        self.assertEqual(len(submitted), 1)
        self.assertIn("6", submitted[0])
        report = json.loads((self.root / "reports/daily-latest.json").read_text())
        self.assertEqual(report["accepted"], 4)
        self.assertFalse(report["courses"][0]["audit_complete"])
        self.assertTrue(report["courses"][1]["audit_complete"])

    def test_crash_before_report_never_reuses_latest_for_any_worker(self):
        api = self.prepare(); self.authorize(api)
        next_day = NOW + timedelta(days=1)
        # Deliberately plausible but unrelated old shared reports.
        for name in ["latest.json", "latest-dry-run.json"]:
            save_state(self.root / "reports" / name, {"inventory_complete": True,
                "accepted": 999, "submissions_sent": 999, "stop_reason": "target_reached"})
        for fail_mode in ["reconcile", "dry_run", "submit"]:
            for code in [0, 1, -9]:
                with self.subTest(mode=fail_mode, exit_code=code):
                    calls = []
                    def child(args, timeout):
                        mode = "dry_run" if "--dry-run" in args else "submit" if "--submit" in args else "reconcile"
                        calls.append(mode)
                        if mode == fail_mode:
                            return code
                        if mode == "dry_run":
                            self.worker_report(args, {"audit_version": 1, "inventory_complete": True,
                                "course_list": [{"id": 5}], "read_errors": [], "candidate_types": {"choice": 4},
                                "stop_reason": "inventory_exhausted"})
                        else:
                            self.worker_report(args)
                        return 0
                    with patch("stepik_solver.application.solving.utcnow", return_value=next_day), patch("stepik_solver.application.daily.utcnow", return_value=next_day):
                        result = run_daily(api, Model(), self.path, read_plan(self.plan_path), 42, 4, child=child)
                    r = json.loads((self.root / "reports/daily-latest.json").read_text())
                    self.assertEqual(result, 3)
                    self.assertEqual(r["stop_reason"], "worker_report_missing")
                    self.assertEqual(r["workers"][-1]["exit_code"], code)
                    self.assertEqual(r["submissions_sent"], None if fail_mode == "submit" else 0)
                    self.assertEqual(r["submission_count_complete"], fail_mode != "submit")
                    self.assertEqual(calls[-1], fail_mode)
                    self.assertEqual(len(api.sent), 4)

    def test_worker_report_binding_and_nonzero_exit_are_enforced(self):
        api = self.prepare(); self.authorize(api)
        for changed in [{"run_id": "0" * 32}, {"account": 99}, {"mode": "submit"},
                        {"finished_at": (NOW - timedelta(seconds=1)).isoformat()}]:
            with self.subTest(changed=changed):
                def child(args, timeout):
                    self.worker_report(args, changed); return 0
                self.assertEqual(run_daily(api, Model(), self.path, read_plan(self.plan_path), 42, 4, child=child), 3)
                r = json.loads((self.root / "reports/daily-latest.json").read_text())
                self.assertEqual(r["stop_reason"], "worker_report_mismatch")
        def child(args, timeout):
            self.worker_report(args); return 1
        self.assertEqual(run_daily(api, Model(), self.path, read_plan(self.plan_path), 42, 4, child=child), 3)
        r = json.loads((self.root / "reports/daily-latest.json").read_text())
        self.assertEqual(r["stop_reason"], "daily_reconciliation_failed")

    def test_nonzero_submit_with_fresh_report_is_not_turned_into_exhaustion(self):
        api = self.prepare(); self.authorize(api)
        next_day = NOW + timedelta(days=1)
        for exit_code in [1, 3, -9]:
            with self.subTest(exit_code=exit_code):
                calls = []
                def child(args, timeout):
                    calls.append(args)
                    if "--dry-run" in args:
                        self.worker_report(args, {"audit_version": 1, "inventory_complete": True,
                            "course_list": [{"id": 5}], "read_errors": [], "candidate_types": {"choice": 4},
                            "stop_reason": "inventory_exhausted"})
                    elif "--submit" in args:
                        self.assertIn("/reports/runs/", args[args.index("--audit-report") + 1])
                        self.worker_report(args, {"stop_reason": "some_failure", "submissions_sent": 0})
                        return exit_code
                    else:
                        self.worker_report(args)
                    return 0
                with patch("stepik_solver.application.solving.utcnow", return_value=next_day), patch("stepik_solver.application.daily.utcnow", return_value=next_day):
                    self.assertEqual(run_daily(api, Model(), self.path, read_plan(self.plan_path), 42, 4, child=child), 3)
                r = json.loads((self.root / "reports/daily-latest.json").read_text())
                self.assertEqual(r["stop_reason"], "worker_submit_failed")
                self.assertEqual(r["workers"][-1]["exit_code"], exit_code)
                self.assertEqual(len(calls), 3)

    def test_nonzero_audit_with_complete_report_never_starts_submit(self):
        api = self.prepare(); self.authorize(api)
        next_day = NOW + timedelta(days=1)
        calls = []
        def child(args, timeout):
            calls.append(args)
            if "--dry-run" in args:
                self.worker_report(args, {"audit_version": 1, "inventory_complete": True,
                    "course_list": [{"id": 5}], "read_errors": [], "candidate_types": {"choice": 4},
                    "stop_reason": "inventory_exhausted"})
                return 1
            self.worker_report(args); return 0
        with patch("stepik_solver.application.solving.utcnow", return_value=next_day), patch("stepik_solver.application.daily.utcnow", return_value=next_day):
            self.assertEqual(run_daily(api, Model(), self.path, read_plan(self.plan_path), 42, 4, child=child), 3)
        self.assertEqual(len(calls), 2)
        report = json.loads((self.root / "reports/daily-latest.json").read_text())
        self.assertEqual(report["stop_reason"], "worker_audit_failed")

    def test_timed_out_write_preserves_uncertainty_and_unknown_post_count(self):
        import subprocess
        api = self.prepare(); self.authorize(api)
        next_day = NOW + timedelta(days=1)
        def child(args, timeout):
            if "--dry-run" in args:
                self.worker_report(args, {"audit_version": 1, "inventory_complete": True,
                    "course_list": [{"id": 5}], "read_errors": [], "candidate_types": {"choice": 4},
                    "stop_reason": "inventory_exhausted"})
            elif "--submit" in args:
                state = load_state(self.path)
                state["jobs"]["99"] = {"phase": "sending"}
                save_state(self.path, state)
                raise subprocess.TimeoutExpired("stepik_solver.application.solving.py", timeout)
            else:
                self.worker_report(args)
            return 0
        with patch("stepik_solver.application.solving.utcnow", return_value=next_day), patch("stepik_solver.application.daily.utcnow", return_value=next_day):
            self.assertEqual(run_daily(api, Model(), self.path, read_plan(self.plan_path), 42, 4, child=child), 3)
        report = json.loads((self.root / "reports/daily-latest.json").read_text())
        self.assertEqual(report["stop_reason"], "worker_timeout")
        self.assertEqual(report["unresolved_count"], 1)
        self.assertIsNone(report["submissions_sent"])
        self.assertEqual(load_state(self.path)["jobs"]["99"]["phase"], "sending")

    def test_utc_guard_is_checked_again_after_a_long_audit(self):
        api = self.prepare(); self.authorize(api)
        next_day = NOW + timedelta(days=1)
        calls = []
        def child(args, timeout):
            calls.append(args)
            self.worker_report(args, {"audit_version": 1, "inventory_complete": True,
                "course_list": [{"id": 5}], "read_errors": [], "candidate_types": {"choice": 4},
                "stop_reason": "inventory_exhausted"})
            return 0
        with patch("stepik_solver.application.solving.utcnow", return_value=next_day), patch("stepik_solver.application.daily.utcnow", return_value=next_day), \
                patch("stepik_solver.application.daily.can_start", side_effect=[True, False]):
            self.assertEqual(run_daily(api, Model(), self.path, read_plan(self.plan_path), 42, 4, child=child), 2)
        self.assertFalse(any("--submit" in args for args in calls))
        report = json.loads((self.root / "reports/daily-latest.json").read_text())
        self.assertEqual(report["stop_reason"], "runtime_or_utc_boundary")


if __name__ == "__main__":
    unittest.main()
