"""Tuna proofs must never be replaced with process success or an early-only cron ping."""
import io
import json
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import requests

from stepik_solver.cli import configure_monitor
from stepik_solver.integrations.tuna_monitors import TunaMonitors
from stepik_solver.monitoring.configuration import validate, validate_url
from stepik_solver.monitoring.ports import PingError
from stepik_solver.monitoring.tuna import run
from stepik_solver.notifications.domain import DayFacts

HOST = 'https://monitor.tuna.am/' + 'A' * 27
DAILY = 'https://monitor.tuna.am/' + 'B' * 27
NOW = datetime(2026, 12, 6, 16, 0, tzinfo=timezone.utc)


class TunaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.settings = {'version': 1, 'provider': 'tuna', 'host_ping_url': HOST,
                         'daily_ping_url': DAILY, 'deadline_utc': '18:00', 'enabled_from': '2026-12-06'}
        self.facts = DayFacts(NOW.date(), 25, 25, 30, has_report=True, reason='target_reached')
        self.calls = []
        calls = self.calls
        class Sender:
            def ping(self, url, *, failure=False):
                assert failure is False
                calls.append(url)
        self.sender = Sender()

    def poll(self, now=NOW):
        return run(self.settings, self.root, 42, 25, self.sender, now=now,
                   facts_source=lambda root, day, *a: self.facts if day == now.date() else replace(self.facts, day=day))

    def test_initial_proof_is_followed_by_fresh_deadline_proof_and_restarts_deduplicate(self):
        self.assertEqual(self.poll()['daily']['stage'], 'early')
        self.poll()
        self.assertEqual(self.calls.count(DAILY), 1)
        self.assertEqual(self.poll(NOW.replace(hour=18))['daily']['stage'], 'due')
        self.poll(NOW.replace(hour=19))
        self.assertEqual(self.calls.count(DAILY), 2)
        self.assertEqual(self.calls.count(HOST), 4)

    def test_incomplete_unknown_or_unresolved_result_never_sends_daily_ping(self):
        for facts in [replace(self.facts, accepted=24), replace(self.facts, has_report=False),
                      replace(self.facts, unresolved=1), replace(self.facts, reason='error'),
                      replace(self.facts, source_error='unknown')]:
            with self.subTest(facts=facts):
                self.facts = facts
                result = self.poll(NOW.replace(hour=18))
                self.assertEqual(result['daily']['signal'], 'missing_success')
        self.assertEqual(self.calls.count(DAILY), 0)
        self.assertEqual(self.calls.count(HOST), 5)

    def test_yesterday_or_corrupt_source_cannot_refresh_daily_check(self):
        self.poll()
        result = self.poll(NOW + timedelta(days=1))
        self.assertEqual(result['daily']['status'], 'error')
        self.assertEqual(self.calls.count(DAILY), 1)
        def broken(*a): raise ValueError('PRIVATE_ANSWER')
        result = run(self.settings, self.root, 42, 25, self.sender, now=NOW, facts_source=broken)
        self.assertEqual(result['host']['status'], 'ok')
        self.assertNotIn('PRIVATE', json.dumps(result))

    def test_shortfall_before_deadline_is_waiting_without_manufacturing_success(self):
        self.facts = replace(self.facts, accepted=0, has_report=False)
        self.assertEqual(self.poll()['daily']['status'], 'waiting')
        self.assertEqual(self.calls, [HOST])

    def test_waiting_after_midnight_does_not_hide_a_missed_previous_day(self):
        self.settings['enabled_from'] = '2026-12-05'
        self.facts = replace(self.facts, accepted=0, has_report=False)
        result = self.poll(NOW.replace(hour=0))
        self.assertEqual(result['daily']['signal'], 'missing_success')
        self.assertEqual(self.calls, [HOST])

    def test_private_receipts_cannot_be_reused_for_another_account_or_target(self):
        self.poll()
        for account, target in [(99, 25), (42, 26)]:
            with self.subTest(account=account, target=target), self.assertRaises(ValueError):
                run(self.settings, self.root, account, target, self.sender, now=NOW)
        self.assertEqual(self.calls, [HOST, DAILY])

    def test_hidden_setup_accepts_tuna_without_printing_urls_or_contacting_provider(self):
        path = self.root / 'config/monitor.json'
        with patch('sys.argv', ['configure-monitor', '--provider', 'tuna', '--settings', str(path)]), \
             patch('sys.stdin.isatty', return_value=True), patch('getpass.getpass', side_effect=[HOST, DAILY]), \
             patch('sys.stdout', new_callable=io.StringIO) as output:
            self.assertEqual(configure_monitor.main(), 0)
            self.assertNotIn(HOST, output.getvalue())
        self.assertEqual(json.loads(path.read_text())['provider'], 'tuna')
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_urls_have_explicit_provider_and_do_not_accept_query_redirect_or_other_host(self):
        self.assertEqual(validate(self.settings), self.settings)
        for url in [HOST + '?state=finish', HOST + '/slug/extra', HOST.replace('https:', 'http:'),
                    HOST.replace('monitor.tuna.am', 'evil.example')]:
            with self.subTest(url=url), self.assertRaises(ValueError): validate_url(url, 'tuna')
        with self.assertRaises(ValueError): validate_url(HOST)

    def test_transport_redacts_urls_avoids_redirects_and_rejects_non_acknowledgements(self):
        class Response:
            status_code = 200
            content = b'OK'
            def close(self): pass
        response = Response()
        class Session:
            def get(self, url, **kwargs):
                self.kwargs = kwargs
                return response
        session = Session()
        sender = TunaMonitors(session=session)
        sender.ping(HOST)
        self.assertFalse(session.trust_env)
        self.assertFalse(session.kwargs['allow_redirects'])
        self.assertEqual(session.kwargs['params'], {'state': 'ping'})
        # Live Tuna records a heartbeat event as HTTP 201 Created with an empty body.
        response.status_code, response.content = 201, b''
        sender.ping(HOST)
        for code, body in [(404, b'OK'), (302, b''), (200, b'<html>error</html>'),
                           (200, b'{"error":"missing"}'), (201, b'{"error":"missing"}')]:
            response.status_code, response.content = code, body
            with self.subTest(code=code, body=body), self.assertRaises(PingError): sender.ping(HOST)
        with self.assertRaises(PingError): sender.ping(HOST, failure=True)
        class Broken:
            def get(self, *a, **k): raise requests.ConnectionError(HOST)
        with self.assertRaises(PingError) as caught: TunaMonitors(session=Broken()).ping(HOST)
        self.assertNotIn(HOST, str(caught.exception))
