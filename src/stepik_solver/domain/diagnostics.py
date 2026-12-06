"""Safe diagnostic results. No credentials, paths or exception strings."""
from dataclasses import asdict, dataclass, field


@dataclass(frozen=True)
class Check:
    name: str
    status: str
    code: str
    details: dict = field(default_factory=dict)


def report(checks, *, offline=False):
    status = "error" if any(c.status == "error" for c in checks) else (
        "warn" if any(c.status == "warn" for c in checks) else "ok")
    return {"status": status, "offline": offline, "checks": [asdict(c) for c in checks],
            "submissions_sent": 0}
