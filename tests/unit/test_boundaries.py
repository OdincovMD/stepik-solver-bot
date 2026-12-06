"""Keep pure rules and independent notifications separated from runtime adapters."""
import ast
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[2] / 'src/stepik_solver'


def imports(path):
    modules = []
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            modules.append(node.module or '')
    return modules


class BoundaryTests(unittest.TestCase):
    def test_domain_and_shared_do_not_reach_network_storage_or_entrypoints(self):
        forbidden = {'requests', 'os', 'pathlib', 'subprocess', 'sqlite3', 'argparse'}
        for area in ['domain', 'shared']:
            for path in (PACKAGE / area).glob('*.py'):
                for name in imports(path):
                    with self.subTest(path=path.name, dependency=name):
                        self.assertNotIn(name.split('.')[0], forbidden)
                        if name.startswith('stepik_solver.'):
                            self.assertIn(name.split('.')[1], {'domain', 'shared'})

    def test_notification_pipeline_cannot_invoke_stepik_or_models(self):
        forbidden = ('stepik_solver.application', 'stepik_solver.cli',
                     'stepik_solver.integrations.stepik', 'stepik_solver.integrations.llm')
        for path in [*(PACKAGE / 'notifications').glob('*.py'), PACKAGE / 'integrations/telegram.py']:
            for name in imports(path):
                with self.subTest(path=path.name, dependency=name):
                    self.assertFalse(name.startswith(forbidden))

    def test_cli_is_not_imported_by_other_layers(self):
        for path in PACKAGE.rglob('*.py'):
            if 'cli' in path.parts or path.name == '__main__.py':
                continue
            for name in imports(path):
                self.assertFalse(name.startswith('stepik_solver.cli'), str(path))

    def test_external_monitor_cannot_invoke_solver_stepik_or_model(self):
        forbidden = ('stepik_solver.application.solving', 'stepik_solver.application.daily',
                     'stepik_solver.integrations.stepik', 'stepik_solver.integrations.llm',
                     'stepik_solver.cli')
        for path in [*(PACKAGE / 'monitoring').glob('*.py'), PACKAGE / 'integrations/healthchecks.py', PACKAGE / 'integrations/tuna_monitors.py']:
            for name in imports(path):
                self.assertFalse(name.startswith(forbidden), str(path))
        for name in imports(PACKAGE / 'monitoring/domain.py'):
            self.assertEqual(name, 'datetime')
