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


def public_summary(facts, *, now, deadline_utc="18:00"):
    """Explicit public allowlist. No account IDs, raw reasons, answers or URLs."""
    stage = tuna_goal_stage(facts, now=now, deadline_utc=deadline_utc)
    if facts.source_error:
        state = "unknown"
    elif facts.unresolved:
        state = "unresolved"
    elif facts.running:
        state = "running"
    elif stage in {"early", "due"}:
        state = "complete"
    elif facts.has_report and facts.reason not in {"target_reached", "target_already_reached"}:
        state = "error" if facts.accepted >= facts.target else "shortfall"
    else:
        state = "pending" if stage == "waiting" else "shortfall"
    known = not facts.source_error
    return {"version": 1, "checked_at": now.isoformat(), "utc_day": now.date().isoformat(),
            "target": facts.target, "accepted": facts.accepted if known else None,
            "submissions": facts.submissions if known else None,
            "shortfall": max(0, facts.target - facts.accepted) if known else None,
            "unresolved": facts.unresolved if known else None, "has_report": facts.has_report,
            "goal_state": state}
