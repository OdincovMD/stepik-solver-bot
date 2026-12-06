"""Private external-check URLs, separate from OAuth, model and Telegram keys."""
import json
import re
import stat
from datetime import date
from pathlib import Path
from uuid import UUID

DEFAULT_MONITOR = Path.home() / ".config/stepik-daily-bot/monitor.json"


def validate_url(value, provider="healthchecks"):
    if provider == "tuna":
        if not isinstance(value, str) or not re.fullmatch(
                r"https://monitor\.tuna\.am/[A-Za-z0-9_-]{16,128}(?:/[a-zA-Z0-9_-]{1,80})?", value):
            raise ValueError("monitor_tuna_ping_url_required")
        return value
    if not isinstance(value, str) or not re.fullmatch(r"https://hc-ping\.com/[0-9a-f-]{36}", value):
        raise ValueError("monitor_uuid_ping_url_required")
    if str(UUID(value.rsplit("/", 1)[1])) != value.rsplit("/", 1)[1]:
        raise ValueError("monitor_uuid_ping_url_required")
    return value


def validate(settings):
    if settings.get("version") != 1 or settings.get("provider") not in {"healthchecks", "tuna"}:
        raise ValueError("monitor_settings_invalid")
    for key in ["host_ping_url", "daily_ping_url"]:
        validate_url(settings[key], settings["provider"])
    if settings["host_ping_url"] == settings["daily_ping_url"]:
        raise ValueError("monitor_checks_must_be_distinct")
    if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", settings["deadline_utc"]):
        raise ValueError("monitor_deadline_invalid")
    date.fromisoformat(settings["enabled_from"])
    if settings.get("proxy_url") and not re.fullmatch(r"(?:http|socks5h)://127\.0\.0\.1:[0-9]{1,5}", settings["proxy_url"]):
        raise ValueError("monitor_proxy_must_be_explicit_loopback")
    return settings


def load_settings(path=DEFAULT_MONITOR):
    path = Path(path)
    if path.is_symlink() or stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise ValueError("monitor_settings_must_be_private")
    try:
        return validate(json.loads(path.read_text()))
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ValueError("monitor_settings_invalid") from None
