"""Read-only diagnostics must never expose or mutate private state."""
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from stepik_solver.application.diagnostics import diagnose
from stepik_solver.domain.diagnostics import Check
from stepik_solver.infrastructure.config import private_text
from stepik_solver.infrastructure.diagnostics import probes
from stepik_solver.infrastructure.journal import save_state
from stepik_solver.monitoring.configuration import validate
from stepik_solver.shared.serialization import digest

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)


class DoctorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.env = self.root / "config/stepik.env"
        self.state_root = self.root / "state"
        self.telegram = self.env.parent / "telegram.json"
        private_text(self.env, "\n".join(["STEPIK_CLIENT_ID=OWNER_CLIENT", "STEPIK_CLIENT_SECRET=OWNER_SECRET",
            "STEPIK_EXPECTED_USER_ID=42", "LLM_PROVIDER=groq", "LLM_API_KEY_FILE=" + str(self.root / "groq.key"),
            "DAILY_TARGET=25", "STATE_DIR=" + str(self.state_root)]) + "\n")
        self.marker = {"version": 1, "account": 42, "target": 25, "model_digest": "model",
            "task_types": ["choice"], "scope_policy": "own_enrolled_courses",
            "authorization_source": "daily_request_after_verified_target", "proof_submissions": list(range(1, 26))}
        self.state = {"version": 2, "account": 42, "jobs": {}, "attempted": {},
            "solved": {str(n): {"date": NOW.date().isoformat(), "verified": True} for n in range(25)},
            "daily_authorization": self.marker}
        save_state(self.state_root / "progress.json", self.state)
        save_state(self.env.parent / "daily-plan.json", self.marker)
        self.report = {"mode": "daily", "account": 42, "target": 25, "utc_day": NOW.date().isoformat(),
            "started_at": NOW.replace(hour=5).isoformat(), "finished_at": NOW.isoformat(), "stop_reason": "target_reached"}
        save_state(self.state_root / "reports/daily-latest.json", self.report)
        case = self
        class Api:
            read_only = False
            def identity(self):
                case.assertTrue(self.read_only)
                return 42
        class Model:
            def preflight(self): return {"digest": "model"}
        self.api = lambda *a, **k: Api()
        self.model = lambda *a, **k: Model()

    def run_checks(self, **kwargs):
        options = dict(telegram_settings=self.telegram, api_factory=self.api,
            groq_factory=self.model, systemd=lambda u: {"ActiveState": "active", "UnitFileState": "enabled"})
        options.update(kwargs)
        return diagnose(probes(self.env, now=NOW, **options), offline=options.get("offline", False))

    def by_name(self, result, name):
        return next(c for c in result["checks"] if c["name"] == name)

    def test_healthy_setup_is_read_only_and_output_contains_no_private_values(self):
        before = {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        result = self.run_checks()
        self.assertEqual(result["status"], "ok")
        self.assertEqual(self.by_name(result, "today")["details"]["accepted"], 25)
        self.assertEqual(result["submissions_sent"], 0)
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()})
        output = json.dumps(result)
        for value in ["OWNER_SECRET", "OWNER_CLIENT", str(self.root), "proof_submissions", "model_digest"]:
            self.assertNotIn(value, output)

    def test_network_failure_does_not_skip_other_checks_or_leak_exceptions(self):
        def denied(*a, **k): raise RuntimeError("PRIVATE_TOKEN_AND_URL")
        result = self.run_checks(api_factory=denied)
        self.assertEqual(result["status"], "error")
        self.assertEqual(self.by_name(result, "stepik")["code"], "check_failed")
        self.assertEqual(self.by_name(result, "model")["status"], "ok")
        self.assertNotIn("PRIVATE_TOKEN", json.dumps(result))

    def test_wrong_account_changed_binding_unresolved_and_stale_day_are_failures(self):
        class Wrong:
            def identity(self): return 99
        class Changed:
            def preflight(self): return {"digest": "other"}
        result = self.run_checks(api_factory=lambda *a, **k: Wrong(), groq_factory=lambda *a, **k: Changed())
        self.assertEqual(self.by_name(result, "stepik")["code"], "oauth_account_mismatch")
        self.assertEqual(self.by_name(result, "model")["code"], "model_binding_changed")
        self.state["jobs"]["9"] = {"phase": "sending", "day": NOW.date().isoformat()}
        save_state(self.state_root / "progress.json", self.state)
        self.assertEqual(self.by_name(self.run_checks(), "journal")["status"], "error")
        self.report["utc_day"] = "2026-12-05"
        save_state(self.state_root / "reports/daily-latest.json", self.report)
        self.assertEqual(self.by_name(self.run_checks(), "today")["code"], "daily_report_missing")

    def test_offline_never_constructs_network_clients_and_disabled_timer_is_visible(self):
        def forbidden(*a, **k): raise AssertionError("network not allowed")
        result = self.run_checks(offline=True, api_factory=forbidden, groq_factory=forbidden,
            telegram_factory=forbidden, systemd=lambda u: {"ActiveState": "inactive", "UnitFileState": "disabled"})
        for name in ["proxy", "stepik", "model", "telegram"]:
            self.assertEqual(self.by_name(result, name)["code"], "offline_mode")
        self.assertEqual(self.by_name(result, "timers")["status"], "warn")

    def test_missing_and_world_readable_config_fail_safely(self):
        self.env.chmod(0o644)
        result = self.run_checks()
        self.assertEqual(self.by_name(result, "configuration")["status"], "error")
        self.assertEqual(self.by_name(result, "stepik")["code"], "configuration_unavailable")
        self.env.unlink()
        self.assertEqual(self.by_name(self.run_checks(), "configuration")["code"], "configuration_missing")

    def test_telegram_check_is_identity_only_and_pending_queue_is_reported(self):
        save_state(self.telegram, {"version": 1, "chat_id": 77, "bot_id": 88,
            "token_file": str(self.root / "telegram.key"), "deadline_utc": "18:00", "enabled_from": "2026-12-06"})
        calls = []
        class Sender:
            def call(self, method, payload=None):
                calls.append(method)
                if method == "getMe": return {"id": 88}
                if method == "getChat": return {"id": 77, "type": "private"}
                raise AssertionError("message forbidden")
        save_state(self.state_root / "notifications/status.json", {"checked_at": NOW.isoformat(), "pending": 1})
        result = self.run_checks(telegram_factory=lambda *a, **k: Sender())
        self.assertEqual(calls, ["getMe", "getChat"])
        self.assertEqual(self.by_name(result, "notification_delivery")["status"], "warn")

    def test_aggregator_rejects_mismatched_results_and_continues(self):
        result = diagnose([("first", lambda: Check("other", "ok", "test")),
                           ("second", lambda: Check("second", "ok", "test"))])
        self.assertEqual(result["checks"][0]["code"], "check_failed")
        self.assertEqual(result["checks"][1]["status"], "ok")

    def test_external_monitor_requires_recent_ack_bound_to_current_private_settings(self):
        from uuid import UUID
        settings = {"version": 1, "provider": "healthchecks", "deadline_utc": "18:00",
            "enabled_from": "2026-12-06", "host_ping_url": 'https://hc-ping.com/' + str(UUID(int=20)),
            "daily_ping_url": 'https://hc-ping.com/' + str(UUID(int=21))}
        validate(settings)
        save_state(self.env.parent / 'monitor.json', settings)
        self.assertEqual(self.by_name(self.run_checks(), 'external_monitor')['code'], 'external_monitor_not_activated')
        status = {'checked_at': NOW.isoformat(), 'settings_digest': digest(settings),
                  'host': {'status': 'ok', 'signal': 'success'}, 'daily': {'status': 'ok', 'signal': 'success'}}
        save_state(self.state_root / 'monitoring/status.json', status)
        self.assertEqual(self.by_name(self.run_checks(), 'external_monitor')['status'], 'ok')
        status['settings_digest'] = 'old_settings'
        save_state(self.state_root / 'monitoring/status.json', status)
        self.assertEqual(self.by_name(self.run_checks(), 'external_monitor')['status'], 'error')
        self.assertNotIn(settings['host_ping_url'], json.dumps(self.run_checks()))
