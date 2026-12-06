"""UTC timestamps shared across journal, API and reports."""
from datetime import datetime, timezone


def parse_time(value):
    if not isinstance(value, str):
        raise ValueError("missing_server_time")
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("ambiguous_server_time")
    return result.astimezone(timezone.utc)


def utcnow():
    return datetime.now(timezone.utc)


def stamp():
    return utcnow().isoformat()
