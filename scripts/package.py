"""Build and validate a source-only ZIP from an explicit public allowlist."""
import argparse
import os
import re
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parent.parent
FILES = [
    "README.md", "README.ru.md", "LICENSE", "CHANGELOG.md", "CONTRIBUTING.md", "SECURITY.md",
    "docs/README.md", "docs/getting-started.md", "docs/operations.md", "docs/architecture.md", "docs/local-model.md", "docs/telegram.md",
    "bot.py", "audit.py", "stepik.py", "solver.py", "groq_solver.py", "storage.py", "config.py",
    "configure.py", "configure_groq.py", "rotate_oauth.py", "daily.py", "daily_status.py", "run_reports.py", "reporting.py",
    "notify.py", "configure_telegram.py", "notifications/__init__.py", "notifications/domain.py",
    "notifications/source.py", "notifications/telegram.py", "notifications/configuration.py",
    "notifications/application.py", "notifications/delivery.py",
    "notifications/ports.py",
    "requirements.txt", ".env.example", ".gitignore", "stepik-daily-bot.service", "stepik-daily-bot.timer",
    "scripts/install-systemd.sh", "scripts/package.py", ".github/workflows/tests.yml",
    "scripts/install-notifications.sh", "deploy/stepik-notify.service", "deploy/stepik-notify.timer",
    "deploy/stepik-watchdog.service", "deploy/stepik-watchdog.timer",
    "tests/test_bot.py", "tests/test_integration.py", "tests/test_gateway.py", "tests/test_audit.py",
    "tests/test_groq.py", "tests/test_daily.py", "tests/test_operations.py", "tests/test_setup.py",
    "tests/test_notifications.py", "tests/test_telegram.py",
]
OUTPUT = ROOT / "dist/stepik-solver-bot.zip"
SECRET_PATTERN = re.compile(rb"gsk_[A-Za-z0-9_-]{20,}|llm_[A-Za-z0-9_-]{32,}|[1-9][0-9]{5,19}:[A-Za-z0-9_-]{20,128}|-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----")


def sources():
    if len(FILES) != len(set(FILES)):
        raise ValueError("duplicate_package_source")
    expected_python = {p.relative_to(ROOT).as_posix() for pattern in ("*.py", "tests/test_*.py", "scripts/*.py", "notifications/*.py") for p in ROOT.glob(pattern)}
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
