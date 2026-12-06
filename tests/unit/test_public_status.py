"""Public status must never expose task data, trust yesterday or perform network I/O."""
import io
import json
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from stepik_solver.cli import monitor
from stepik_solver.infrastructure.journal import save_state
from stepik_solver.monitoring.dashboard import export_status
from stepik_solver.monitoring.domain import public_summary
from stepik_solver.notifications.domain import DayFacts

NOW = datetime(2026, 12, 6, 18, tzinfo=timezone.utc)


class PublicStatusTests(unittest.TestCase):
    def setUp(self):
        self.facts = DayFacts(NOW.date(), 25, 25, 30, has_report=True, reason='target_reached')

    def test_completed_summary_contains_only_public_allowlist(self):
        result = public_summary(self.facts, now=NOW)
        self.assertEqual(result['goal_state'], 'complete')
        self.assertEqual((result['accepted'], result['submissions'], result['shortfall']), (25, 30, 0))
        self.assertEqual(set(result), {'version','checked_at','utc_day','target','accepted','submissions',
                                     'shortfall','unresolved','has_report','goal_state'})

    def test_error_unresolved_and_running_cannot_look_completed(self):
        for updates, expected in [({'unresolved':1},'unresolved'), ({'running':True},'running'),
                ({'reason':'private_internal_error'},'error'), ({'accepted':24},'shortfall'),
                ({'has_report':False},'shortfall')]:
            with self.subTest(updates=updates):
                result = public_summary(replace(self.facts, **updates), now=NOW)
                self.assertEqual(result['goal_state'], expected)
                self.assertNotIn('private_internal_error', json.dumps(result))

    def test_source_error_hides_all_unknown_counters(self):
        result = public_summary(replace(self.facts, source_error='PRIVATE_ANSWER'), now=NOW)
        self.assertEqual(result['goal_state'], 'unknown')
        for key in ['accepted','submissions','shortfall','unresolved']:
            self.assertIsNone(result[key])
        self.assertNotIn('PRIVATE', json.dumps(result))

    def test_pending_before_deadline_and_yesterday_rejected(self):
        result = public_summary(replace(self.facts, accepted=0, has_report=False), now=NOW.replace(hour=4))
        self.assertEqual(result['goal_state'], 'pending')
        with self.assertRaises(ValueError):
            public_summary(replace(self.facts, day=NOW.date()-timedelta(days=1)), now=NOW)

    def test_export_is_public_but_leaves_private_files_unchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)/'private';config=Path(folder)/'config';output=Path(folder)/'public/status.json'
            save_state(root/'progress.json', {'private':'PRIVATE_ANSWER'})
            before=(root/'progress.json').read_bytes()
            result=export_status(root,42,25,output,now=NOW,private_config=config,
                                 facts_source=lambda *a,**k:self.facts)
            self.assertEqual(json.loads(output.read_text()),result)
            self.assertEqual(output.stat().st_mode & 0o777, 0o644)
            self.assertEqual((root/'progress.json').read_bytes(),before)
            self.assertNotIn('PRIVATE',output.read_text())
            for path in [root/'progress.json',config/'key.json']:
                with self.assertRaises(ValueError):
                    export_status(root,42,25,path,now=NOW,private_config=config)

    def test_cli_export_does_not_construct_network_transport_or_require_tuna(self):
        with tempfile.TemporaryDirectory() as folder:
            folder=Path(folder);env=folder/'config/stepik.env';env.parent.mkdir()
            env.write_text('STEPIK_EXPECTED_USER_ID=42\nDAILY_TARGET=25\nSTATE_DIR='+str(folder/'state')+'\n')
            env.chmod(0o600)
            output=folder/'public/status.json'
            with patch('sys.argv',['monitor','--env-file',str(env),'--export-status',str(output)]), \
                 patch('stepik_solver.cli.monitor.TunaMonitors') as transport, \
                 patch('stepik_solver.cli.monitor.utcnow',return_value=NOW), \
                 patch('sys.stdout',new_callable=io.StringIO) as stdout:
                self.assertEqual(monitor.main(),0)
                transport.assert_not_called()
                self.assertNotIn('42',stdout.getvalue())
                self.assertEqual(json.loads(output.read_text())['goal_state'],'shortfall')
