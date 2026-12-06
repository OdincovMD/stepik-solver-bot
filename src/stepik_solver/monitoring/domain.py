"""Daily monitoring policy over safe read-only facts; no I/O."""
from datetime import datetime, time, timedelta, timezone


def goal_signal(today, previous, *, now, enabled_from, deadline_utc):
    if (today.day != now.date() or previous.day != now.date() - timedelta(days=1)
            or enabled_from > now.date()):
        raise ValueError("monitor_day_mismatch")
    def complete(facts):
        return (not facts.source_error and facts.has_report and facts.accepted >= facts.target
                and facts.unresolved == 0 and facts.reason in {"target_reached", "target_already_reached"})

    if complete(today):
        return "success", "today_target_confirmed"
    hour, minute = map(int, deadline_utc.split(":"))
    due = datetime.combine(now.date(), time(hour, minute), tzinfo=timezone.utc)
    evaluated = today if now >= due else previous
    if evaluated.day < enabled_from:
        return "success", "first_deadline_not_due"
    return ("success", "last_due_target_confirmed") if complete(evaluated) else (
        "failure", "last_due_target_not_confirmed")


def tuna_goal_stage(facts, *, now, deadline_utc):
    """An early proof arms a new check; a fresh proof at the deadline satisfies cron."""
    if facts.day != now.date():
        raise ValueError("monitor_day_mismatch")
    complete = (not facts.source_error and facts.has_report and facts.accepted >= facts.target
                and facts.unresolved == 0 and facts.reason in {"target_reached", "target_already_reached"})
    hour, minute = map(int, deadline_utc.split(":"))
    due = datetime.combine(now.date(), time(hour, minute), tzinfo=timezone.utc)
    if not complete:
        return "waiting" if now < due else "missing"
    return "early" if now < due else "due"
