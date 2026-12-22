"""Build and validate a source-only ZIP from an explicit public allowlist."""
import argparse
import os
import re
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parent.parent
FILES = [
    '.env.example',
    '.github/workflows/tests.yml',
    '.gitignore',
    'CHANGELOG.md',
    'CONTRIBUTING.md',
    'LICENSE',
    'README.md',
    'README.ru.md',
    'SECURITY.md',
    'deploy/systemd/stepik-daily-bot.service',
    'deploy/systemd/stepik-daily-bot.timer',
    'deploy/systemd/stepik-dashboard.service',
    'deploy/systemd/stepik-dashboard.timer',
    'deploy/systemd/stepik-heartbeat.service',
    'deploy/systemd/stepik-heartbeat.timer',
    'deploy/systemd/stepik-notify.service',
    'deploy/systemd/stepik-notify.timer',
    'deploy/systemd/stepik-watchdog.service',
    'deploy/systemd/stepik-watchdog.timer',
    'docs/README.md',
    'docs/architecture.md',
    'docs/development.md',
    'docs/diagnostics.md',
    'docs/cloudflare.md',
    'docs/dashboard.md',
    'docs/getting-started.md',
    'docs/local-model.md',
    'docs/model-routing.md',
    'docs/operations.md',
    'docs/telegram.md',
    'docs/tuna-monitoring.md',
    'pyproject.toml',
    'scripts/install-monitor.sh',
    'scripts/install-dashboard.sh',
    'scripts/install-notifications.sh',
    'scripts/install-systemd.sh',
    'scripts/package.py',
    'src/stepik_solver/__init__.py',
    'src/stepik_solver/__main__.py',
    'src/stepik_solver/application/__init__.py',
    'src/stepik_solver/application/credentials.py',
    'src/stepik_solver/application/daily.py',
    'src/stepik_solver/application/diagnostics.py',
    'src/stepik_solver/application/inventory.py',
    'src/stepik_solver/application/model_routing.py',
    'src/stepik_solver/application/routing_authorization.py',
    'src/stepik_solver/application/setup.py',
    'src/stepik_solver/application/solving.py',
    'src/stepik_solver/application/verification.py',
    'src/stepik_solver/cli/__init__.py',
    'src/stepik_solver/cli/bot.py',
    'src/stepik_solver/cli/cloudflare.py',
    'src/stepik_solver/cli/configure_monitor.py',
    'src/stepik_solver/cli/daily.py',
    'src/stepik_solver/cli/doctor.py',
    'src/stepik_solver/cli/groq.py',
    'src/stepik_solver/cli/main.py',
    'src/stepik_solver/cli/monitor.py',
    'src/stepik_solver/cli/notify.py',
    'src/stepik_solver/cli/oauth.py',
    'src/stepik_solver/cli/routing.py',
    'src/stepik_solver/cli/setup.py',
    'src/stepik_solver/cli/status.py',
    'src/stepik_solver/cli/telegram.py',
    'src/stepik_solver/domain/__init__.py',
    'src/stepik_solver/domain/answers.py',
    'src/stepik_solver/domain/diagnostics.py',
    'src/stepik_solver/domain/inventory.py',
    'src/stepik_solver/domain/model_routing.py',
    'src/stepik_solver/domain/progress.py',
    'src/stepik_solver/domain/reporting.py',
    'src/stepik_solver/infrastructure/__init__.py',
    'src/stepik_solver/infrastructure/checkpoints.py',
    'src/stepik_solver/infrastructure/config.py',
    'src/stepik_solver/infrastructure/diagnostics.py',
    'src/stepik_solver/infrastructure/journal.py',
    'src/stepik_solver/infrastructure/model_routing.py',
    'src/stepik_solver/infrastructure/plans.py',
    'src/stepik_solver/infrastructure/reports.py',
    'src/stepik_solver/integrations/__init__.py',
    'src/stepik_solver/integrations/diagnostic_http.py',
    'src/stepik_solver/integrations/llm/__init__.py',
    'src/stepik_solver/integrations/llm/factory.py',
    'src/stepik_solver/integrations/llm/chat.py',
    'src/stepik_solver/integrations/llm/cloudflare.py',
    'src/stepik_solver/integrations/llm/groq.py',
    'src/stepik_solver/integrations/llm/local.py',
    'src/stepik_solver/integrations/stepik.py',
    'src/stepik_solver/integrations/systemd.py',
    'src/stepik_solver/integrations/telegram.py',
    'src/stepik_solver/integrations/tuna_monitors.py',
    'src/stepik_solver/monitoring/__init__.py',
    'src/stepik_solver/monitoring/application.py',
    'src/stepik_solver/monitoring/configuration.py',
    'src/stepik_solver/monitoring/domain.py',
    'src/stepik_solver/monitoring/dashboard.py',
    'src/stepik_solver/monitoring/ports.py',
    'src/stepik_solver/notifications/__init__.py',
    'src/stepik_solver/notifications/application.py',
    'src/stepik_solver/notifications/configuration.py',
    'src/stepik_solver/notifications/delivery.py',
    'src/stepik_solver/notifications/domain.py',
    'src/stepik_solver/notifications/ports.py',
    'src/stepik_solver/notifications/source.py',
    'src/stepik_solver/shared/__init__.py',
    'src/stepik_solver/shared/clock.py',
    'src/stepik_solver/shared/errors.py',
    'src/stepik_solver/shared/serialization.py',
    'tests/__init__.py',
    'tests/integration/__init__.py',
    'tests/integration/test_cli.py',
    'tests/integration/test_operations.py',
    'tests/integration/test_stepik_wire.py',
    'tests/support/__init__.py',
    'tests/support/fixtures.py',
    'tests/support/transports.py',
    'tests/unit/__init__.py',
    'tests/unit/test_boundaries.py',
    'tests/unit/test_daily.py',
    'tests/unit/test_doctor.py',
    'tests/unit/test_groq.py',
    'tests/unit/test_cloudflare.py',
    'tests/unit/test_inventory.py',
    'tests/unit/test_model_validation.py',
    'tests/unit/test_model_routing.py',
    'tests/unit/test_monitoring.py',
    'tests/unit/test_public_status.py',
    'tests/unit/test_notifications.py',
    'tests/unit/test_setup.py',
    'tests/unit/test_solving.py',
    'tests/unit/test_telegram.py',
    'tests/unit/test_tuna_monitors.py',
]
OUTPUT = ROOT / "dist/stepik-solver-bot.zip"
SECRET_PATTERN = re.compile(rb"gsk_[A-Za-z0-9_-]{20,}|cfut_[A-Za-z0-9_-]{20,}|llm_[A-Za-z0-9_-]{32,}|[1-9][0-9]{5,19}:[A-Za-z0-9_-]{20,128}|https://monitor\.tuna\.am/[A-Za-z0-9_-]{16,128}|https://hc-ping\.com/[0-9a-f]{8}-[0-9a-f-]{27}|-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----")


def sources():
    if len(FILES) != len(set(FILES)):
        raise ValueError("duplicate_package_source")
    expected_python = {p.relative_to(ROOT).as_posix() for pattern in ("src/**/*.py", "tests/**/*.py", "scripts/*.py") for p in ROOT.glob(pattern)}
    if not expected_python <= set(FILES):
        raise ValueError("python_source_missing_from_allowlist")
    result = {}
    for name in FILES:
        path = ROOT / name
        if path.is_symlink() or not path.is_file() or ".." in Path(name).parts:
            raise ValueError("invalid_package_source")
        data = path.read_bytes()
        if SECRET_PATTERN.search(data):
            raise ValueError("credential_pattern_in_source_" + name.replace("/", "_"))
        result[name] = data
    return result


def build():
    content = sources()
    OUTPUT.parent.mkdir(exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".source-", suffix=".zip", dir=OUTPUT.parent)
    os.close(fd)
    try:
        with ZipFile(temporary, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
            for name, data in content.items():
                entry = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                entry.compress_type = ZIP_DEFLATED
                entry.external_attr = (0o100755 if name.endswith(".sh") else 0o100644) << 16
                archive.writestr(entry, data)
        os.replace(temporary, OUTPUT)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return OUTPUT


def check(path):
    content = sources()
    with ZipFile(path) as archive:
        if len(archive.namelist()) != len(FILES) or set(archive.namelist()) != set(FILES):
            raise ValueError("package_allowlist_mismatch")
        if any(archive.read(name) != data for name, data in content.items()):
            raise ValueError("package_content_mismatch")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Also validate contents after building")
    args = parser.parse_args()
    output = build()
    if args.check:
        check(output)
    print(output)


if __name__ == "__main__":
    main()
