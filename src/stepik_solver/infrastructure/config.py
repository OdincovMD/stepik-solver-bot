"""Minimal local configuration. Values are never echoed or included in errors."""
import os
import re
import stat
import tempfile
from pathlib import Path

ALLOWED = {"STEPIK_CLIENT_ID", "STEPIK_CLIENT_SECRET", "STEPIK_EXPECTED_USER_ID",
           "LLM_MODEL", "LLM_BASE_URL", "LLM_API_KEY_FILE",
           "LLM_MAX_TOKENS", "LLM_PROVIDER", "LLM_PROXY_URL", "LLM_ROUTING_FILE", "DAILY_TARGET", "STATE_DIR"}

DEFAULT_ENV = Path.home() / ".config/stepik-daily-bot/stepik.env"
DEFAULT_STATE = Path.home() / ".local/state/stepik-daily-bot"


def read_env(path):
    path = Path(path)
    if not path.exists():
        return {}  # systemd may supply the environment instead
    if path.is_symlink() or stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise ValueError("env_file_must_be_private_chmod_600")
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if not separator or key not in ALLOWED or not re.fullmatch(r"[^\s'\"`$\\]+", value):
            raise ValueError("invalid_env_file")
        if key in values:
            raise ValueError("duplicate_env_key")
        values[key] = value
    return values


def load_env(path):
    for key, value in read_env(path).items():
        os.environ.setdefault(key, value)


def private_text(path, text, *, replace=True):
    """Publish a 0600 file atomically, optionally requiring an unused name."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.parent.chmod(0o700)
    if path.is_symlink():
        raise ValueError("private_config_symlink_forbidden")
    fd, name = tempfile.mkstemp(prefix=".config-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        if replace:
            os.replace(name, path)
        else:
            os.link(name, path)  # Atomic no-overwrite publication, including racing setup processes.
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(name):
            os.unlink(name)
