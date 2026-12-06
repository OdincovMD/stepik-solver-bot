"""External watchdog policy, strict acknowledgement and private setup; offline."""
import io
import json
import tempfile
import unittest
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from stepik_solver.cli import configure_monitor, monitor
from stepik_solver.infrastructure.journal import save_state, state_lock
from stepik_solver.monitoring.application import run
from stepik_solver.monitoring.configuration import load_settings
from stepik_solver.monitoring.domain import goal_signal
from stepik_solver.notifications.domain import DayFacts

NOW = datetime(2026, 12, 6, 18, 0, tzinfo=timezone.utc)
HOST = 'https://monitor.tuna.am/' + 'C' * 27
DAILY = 'https://monitor.tuna.am/' + 'D' * 27


class MonitoringTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.settings = {"version": 1, "provider": "tuna", "host_ping_url": HOST,
            "daily_ping_url": DAILY, "deadline_utc": "18:00", "enabled_from": "2026-12-06"}
        self.today = DayFacts(NOW.date(), 25, 25, 30, has_report=True, reason="target_reached")
        self.previous = replace(self.today, day=NOW.date() - timedelta(days=1))

    def policy(self, today=None, previous=None, now=NOW, enabled=date(2026, 12, 6)):
        return goal_signal(today or self.today, previous or self.previous, now=now,
                           enabled_from=enabled, deadline_utc="18:00")

    def test_only_confirmed_complete_day_can_signal_success_at_deadline(self):
        self.assertEqual(self.policy()[0], "success")
        for facts in [replace(self.today, accepted=24), replace(self.today, has_report=False),
                      replace(self.today, source_error="broken"), replace(self.today, unresolved=1),
                      replace(self.today, reason="error")]:
            with self.subTest(facts=facts): self.assertEqual(self.policy(today=facts)[0], "failure")

    def test_warmup_and_midnight_never_falsely_recover_a_missed_previous_day(self):
        empty = replace(self.today, accepted=0, has_report=False)
        self.assertEqual(self.policy(today=empty, now=NOW.replace(hour=17))[1], "first_deadline_not_due")
        # With yesterday already monitored, its failure remains until today's success/deadline.
        yesterday_failed = replace(self.previous, accepted=0)
        self.assertEqual(self.policy(today=empty, previous=yesterday_failed, now=NOW.replace(hour=0),
                                     enabled=date(2026, 12, 5))[0], "failure")
        self.assertEqual(self.policy(previous=yesterday_failed, now=NOW.replace(hour=5),
                                     enabled=date(2026, 12, 5))[0], "success")
        with self.assertRaises(ValueError):
            self.policy(today=self.previous)

    def test_successful_run_sends_no_task_data_and_never_takes_solver_lock(self):
        calls = []
        class Sender:
            def ping(self, url): calls.append(url)
        def facts(root, day, target, account): return self.today if day == NOW.date() else self.previous
        original = {"private": "PRIVATE_TASK_ANSWER"}
        save_state(self.root / "progress.json", original)
        before = (self.root / "progress.json").read_bytes()
        with state_lock(self.root):
            result = run(self.settings, self.root, 42, 25, Sender(), now=NOW, facts_source=facts)
        self.assertEqual(calls, [HOST, DAILY])
        self.assertEqual(result["daily"]["signal"], "success")
        self.assertEqual((self.root / "progress.json").read_bytes(), before)
        self.assertEqual((self.root / "monitoring/status.json").stat().st_mode & 0o777, 0o600)
        self.assertNotIn("PRIVATE", json.dumps(result))

    def test_host_failure_does_not_block_daily_proof_or_leak_exceptions(self):
        calls = []
        class Sender:
            def ping(self, url):
                calls.append(url)
                if url == HOST: raise RuntimeError("PRIVATE_URL")
        def facts(root, day, target, account): return self.today
        result = run(self.settings, self.root, 42, 25, Sender(), now=NOW, facts_source=facts)
        self.assertEqual(calls, [HOST, DAILY])
        self.assertNotIn("PRIVATE", json.dumps(result))
        self.assertEqual(result["daily"]["signal"], "success")

    def test_settings_are_private_and_setup_hides_urls_without_sending_or_enabling(self):
        path = self.root / 'config/monitor.json'
        with patch('sys.argv', ['stepik-solver configure-monitor', '--settings', str(path)]), \
             patch('sys.stdin.isatty', return_value=True), \
             patch('getpass.getpass', side_effect=[HOST, DAILY]), \
             patch('sys.stdout', new_callable=io.StringIO) as output:
            self.assertEqual(configure_monitor.main(), 0)
            self.assertNotIn(HOST, output.getvalue())
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(load_settings(path)['host_ping_url'], HOST)
        before = path.read_bytes()
        with patch('sys.argv', ['setup', '--settings', str(path)]), patch('sys.stdin.isatty', return_value=True), \
             patch('getpass.getpass') as prompt, patch('sys.stdout', new_callable=io.StringIO):
            self.assertEqual(configure_monitor.main(), 1)
            prompt.assert_not_called()
        self.assertEqual(path.read_bytes(), before)
        path.chmod(0o644)
        with self.assertRaises(ValueError): load_settings(path)

    def test_cli_check_never_constructs_transport_or_echoes_bad_url(self):
        path = self.root / 'monitor.json';save_state(path, self.settings)
        with patch('sys.argv', ['monitor', '--settings', str(path), '--check']), \
             patch('stepik_solver.cli.monitor.TunaMonitors') as transport, \
             patch('sys.stdout', new_callable=io.StringIO) as output:
            self.assertEqual(monitor.main(), 0)
            transport.assert_not_called()
            self.assertNotIn(HOST, output.getvalue())
