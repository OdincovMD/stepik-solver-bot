"""Notification policy and read-only orchestration; no Telegram/Stepik network."""
import ast
import tempfile
import unittest
from dataclasses import replace
from datetime import date, datetime, timezone
from pathlib import Path

from stepik_solver.infrastructure.journal import save_state, state_lock
from stepik_solver.integrations.telegram import DeliveryError
from stepik_solver.notifications.application import run
from stepik_solver.notifications.domain import DayFacts, notification
from stepik_solver.notifications.source import read_day, writer_active

DAY = date(2026, 12, 5)
NOW = datetime(2026, 12, 5, 18, 0, tzinfo=timezone.utc)


class Sender:
    def __init__(self): self.sent = []; self.fail = False
    def send(self, chat_id, text):
        if self.fail: raise DeliveryError('telegram_transport_failed')
        self.sent.append((chat_id, text)); return len(self.sent)


class NotificationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.settings = {'chat_id': 77, 'bot_id': 123456, 'enabled_from': DAY.isoformat(), 'deadline_utc': '18:00'}
        self.sender = Sender()
        self.state = {'version': 2, 'account': 42, 'solved': {}, 'jobs': {}, 'attempted': {}}
        self.save()

    def save(self): save_state(self.root / 'progress.json', self.state)

    def report(self, reason='target_reached', accepted=25, day=DAY):
        report = {'mode': 'daily', 'account': 42, 'target': 25, 'utc_day': day.isoformat(),
                  'started_at': day.isoformat() + 'T05:00:00+00:00',
                  'finished_at': day.isoformat() + 'T05:03:00+00:00', 'stop_reason': reason, 'accepted': accepted}
        save_state(self.root / 'reports' / ('daily-' + day.isoformat() + 'T05-00-00.json'), report)

    def accepted(self, count, day=DAY):
        for sid in range(count): self.state['solved'][str(sid)] = {'date': day.isoformat(), 'verified': True}
        self.save()

    def test_domain_success_shortfall_zero_missing_and_unknown(self):
        success = DayFacts(DAY, 25, 25, 29, has_report=True, reason='target_reached')
        event = notification(success)
        self.assertIn('25/25', event.text)
        self.assertIn('✅', event.text)
        self.assertIn('Недобор: 0', event.text)
        for facts, fragment in [(replace(success, accepted=5), 'не достигнута'),
                                (replace(success, accepted=0), 'ни одного'),
                                (replace(success, has_report=False, accepted=0), 'Нет завершённого'),
                                (replace(success, source_error='unavailable'), 'Счётчик неизвестен')]:
            with self.subTest(fragment=fragment): self.assertIn(fragment, notification(facts, deadline=True).text)
        self.assertIsNone(notification(replace(success, has_report=False)))
        self.assertIsNone(notification(replace(success, running=True)))
        self.assertIn('ещё работает', notification(replace(success, running=True, accepted=4), deadline=True).text)
        self.assertIn('неопределённые', notification(replace(success, unresolved=1)).text)

    def test_watchdog_detects_no_run_without_starting_solver(self):
        before = (self.root / 'progress.json').read_bytes()
        result = run(self.settings, self.root, 42, 25, self.sender, now=NOW, watchdog=True)
        self.assertEqual(result['sent'], 1)
        self.assertIn('Нет завершённого отчёта', self.sender.sent[0][1])
        self.assertIn('0/25', self.sender.sent[0][1])
        self.assertEqual((self.root / 'progress.json').read_bytes(), before)
        self.assertFalse((self.root / 'reports').exists())

    def test_completion_and_watchdog_deduplicate_across_restarts(self):
        self.accepted(25); self.report()
        result = run(self.settings, self.root, 42, 25, self.sender, now=NOW.replace(hour=6))
        self.assertEqual(result['sent'], 1)
        run(self.settings, self.root, 42, 25, self.sender, now=NOW, watchdog=True)
        run(self.settings, self.root, 42, 25, self.sender, now=NOW)
        self.assertEqual(len(self.sender.sent), 1)

    def test_telegram_failure_retries_without_changing_solver_and_recovery_supersedes_stale_alarm(self):
        self.report('inventory_exhausted', 0); before = (self.root / 'progress.json').read_bytes()
        self.sender.fail = True
        result = run(self.settings, self.root, 42, 25, self.sender, now=NOW)
        self.assertEqual(result['pending'], 1)
        self.assertEqual((self.root / 'progress.json').read_bytes(), before)
        self.accepted(25); self.report(); self.sender.fail = False
        result = run(self.settings, self.root, 42, 25, self.sender, now=NOW)
        self.assertEqual(result['pending'], 0)
        self.assertEqual(len(self.sender.sent), 1)
        self.assertIn('25/25', self.sender.sent[0][1])

    def test_watchdog_catches_yesterday_after_reboot_but_ignores_days_before_pairing(self):
        run(self.settings, self.root, 42, 25, self.sender, now=NOW.replace(hour=17), watchdog=True)
        self.assertEqual(self.sender.sent, [])
        tomorrow = NOW.replace(day=6, hour=0)
        run(self.settings, self.root, 42, 25, self.sender, now=tomorrow, watchdog=True)
        self.assertEqual(len(self.sender.sent), 1)
        self.assertIn(DAY.isoformat(), self.sender.sent[0][1])
        self.assertNotIn('2026-12-04', self.sender.sent[0][1])

    def test_stale_report_wrong_account_and_corrupt_state_never_report_success(self):
        self.accepted(25); self.report(day=date(2026, 12, 4))
        facts = read_day(self.root, DAY, 25, 42)
        self.assertFalse(facts.has_report)
        self.assertNotIn('✅', notification(facts, deadline=True).text)
        self.assertTrue(read_day(self.root, DAY, 25, 99).source_error)
        (self.root / 'progress.json').write_text('PRIVATE_BROKEN_CONTENT')
        facts = read_day(self.root, DAY, 25, 42)
        self.assertIn('Счётчик неизвестен', notification(facts).text)
        self.assertNotIn('PRIVATE_BROKEN_CONTENT', notification(facts).text)

    def test_only_verified_solutions_count_and_next_day_inflight_job_is_not_old_day_alarm(self):
        self.state['solved'] = {'1': {'date': DAY.isoformat(), 'verified': False},
                                '2': {'date': '2026-12-04', 'verified': True}}
        self.state['jobs'] = {'3': {'day': '2026-12-06', 'phase': 'sending'}}; self.save()
        facts = read_day(self.root, DAY, 25, 42)
        self.assertEqual(facts.accepted, 0); self.assertEqual(facts.unresolved, 0)

    def test_active_writer_detected_without_taking_its_lock(self):
        self.assertFalse(writer_active(self.root))
        with state_lock(self.root): self.assertTrue(writer_active(self.root))
        with state_lock(self.root / 'daily-run'): self.assertTrue(writer_active(self.root))

    def test_domain_has_no_infrastructure_imports(self):
        path = Path(__file__).resolve().parents[2] / 'src/stepik_solver/notifications/domain.py'
        modules = set()
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import): modules.update(n.name for n in node.names)
            elif isinstance(node, ast.ImportFrom): modules.add(node.module)
        self.assertTrue(modules <= {'dataclasses', 'datetime'})
        for name in ['application', 'source', 'delivery', 'telegram']:
            path = path.with_name(name + '.py') if name != 'telegram' else path.parent.parent / 'integrations/telegram.py'
            imports = [n.module for n in ast.walk(ast.parse(path.read_text())) if isinstance(n, ast.ImportFrom)]
            self.assertFalse(set(imports) & {'bot', 'stepik', 'solver', 'groq_solver', 'daily'})

    def test_rate_limit_defers_retry_and_oneshot_starting_state_is_active(self):
        from datetime import timedelta
        from types import SimpleNamespace
        from unittest.mock import patch

        from stepik_solver.cli import notify
        self.report('inventory_exhausted', 0)
        class Limited:
            calls = 0
            def send(self, chat, text):
                self.calls += 1
                if self.calls == 1: raise DeliveryError('telegram_http_429', retry_after=600)
                return 99
        sender = Limited()
        run(self.settings, self.root, 42, 25, sender, now=NOW)
        self.accepted(25); self.report()
        run(self.settings, self.root, 42, 25, sender, now=NOW + timedelta(minutes=5))
        self.assertEqual(sender.calls, 1)
        result = run(self.settings, self.root, 42, 25, sender, now=NOW + timedelta(minutes=10))
        self.assertEqual(result['pending'], 0)
        self.assertEqual(sender.calls, 2)
        with patch('stepik_solver.cli.notify.subprocess.run', return_value=SimpleNamespace(stdout='activating\n')):
            self.assertTrue(notify.running())


if __name__ == '__main__': unittest.main()
