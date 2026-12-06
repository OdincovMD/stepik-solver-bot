"""Exercise installed entrypoints away from the checkout, without credentials."""
import os
import subprocess
import sys
import tempfile
import unittest

from stepik_solver.cli.main import COMMANDS


class CommandTests(unittest.TestCase):
    def command(self, *args):
        env = dict(os.environ)
        env.pop('PYTHONPATH', None)
        with tempfile.TemporaryDirectory() as folder:
            return subprocess.run([sys.executable, '-m', 'stepik_solver', *args],
                                  cwd=folder, env=env, capture_output=True, text=True, timeout=15)

    def test_all_subcommands_have_help_outside_checkout(self):
        for command in COMMANDS:
            with self.subTest(command=command):
                result = self.command(command, '--help')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('usage:', result.stdout)

    def test_version_and_unknown_command(self):
        self.assertEqual(self.command('--version').stdout.strip(), '0.1.0')
        self.assertEqual(self.command('unknown-command').returncode, 2)

    def test_root_help_does_not_load_network_or_solver(self):
        code = '''import sys
from stepik_solver.cli.main import main
try:
    main(['--help'])
except SystemExit as exc:
    assert exc.code == 0
assert 'requests' not in sys.modules
assert 'stepik_solver.application.solving' not in sys.modules
assert 'stepik_solver.integrations.telegram' not in sys.modules
'''
        with tempfile.TemporaryDirectory() as folder:
            result = subprocess.run([sys.executable, '-c', code], cwd=folder,
                                    capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
