"""Independent heartbeat and daily-goal pulses; never calls Stepik or a model."""
from datetime import date, timedelta

from stepik_solver.infrastructure.journal import save_state, state_lock
from stepik_solver.monitoring.domain import goal_signal
from stepik_solver.monitoring.ports import PingSender
from stepik_solver.notifications.source import read_day
from stepik_solver.shared.serialization import digest


def run(settings, root, account, target, sender: PingSender, *, now, facts_source=read_day):
    folder = root / "monitoring"
    with state_lock(folder):
        statuses = {}
        # A corrupt daily journal must not prevent the independent host pulse.
        try:
            sender.ping(settings["host_ping_url"])
            statuses["host"] = {"status": "ok", "signal": "success"}
        except Exception:
            statuses["host"] = {"status": "error", "code": "host_ping_failed"}
        try:
            today = facts_source(root, now.date(), target, account)
            previous = facts_source(root, now.date() - timedelta(days=1), target, account)
            signal, reason = goal_signal(today, previous, now=now,
                enabled_from=date.fromisoformat(settings["enabled_from"]), deadline_utc=settings["deadline_utc"])
        except Exception:
            signal, reason = "failure", "daily_source_unavailable"
        try:
            sender.ping(settings["daily_ping_url"], failure=signal == "failure")
            statuses["daily"] = {"status": "ok", "signal": signal, "reason": reason}
        except Exception:
            statuses["daily"] = {"status": "error", "code": "daily_ping_failed"}
        result = {"checked_at": now.isoformat(), "settings_digest": digest(settings), **statuses}
        save_state(folder / "status.json", result)
        return result
