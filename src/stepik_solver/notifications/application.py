"""Notification use case: compose a read-only source, policy and delivery adapter."""
import json
from datetime import date, datetime, time, timedelta, timezone

from stepik_solver.infrastructure.journal import save_state, state_lock

from .delivery import dispatch
from .domain import notification
from .ports import MessageSender
from .source import read_day, read_model_events


def run(settings, root, account, target, sender: MessageSender, *, now=None, running=False, watchdog=False):
    now = now or datetime.now(timezone.utc)
    today = now.date()
    deadline_hour, deadline_minute = map(int, settings["deadline_utc"].split(":"))
    events = []
    for day in [today - timedelta(days=1), today]:
        if day < date.fromisoformat(settings["enabled_from"]):
            continue
        due = datetime.combine(day, time(deadline_hour, deadline_minute), tzinfo=timezone.utc)
        if watchdog and now < due:
            continue
        facts = read_day(root, day, target, account, running=running and day == today)
        event = notification(facts, deadline=now >= due)
        if event:
            events.append(event)
    events.extend(read_model_events(root, today, account))
    folder = root / "notifications"
    with state_lock(folder):
        path = folder / "delivery.json"
        namespace = {"account": account, "chat_id": settings["chat_id"], "bot_id": settings["bot_id"]}
        state = json.loads(path.read_text()) if path.exists() else {"version": 1, "destination": namespace, "events": {}}
        if state.get("version") != 1 or state.get("destination") != namespace or not isinstance(state.get("events"), dict):
            raise ValueError("notification_destination_or_journal_changed")
        result = dispatch(path, state, events, sender, settings["chat_id"], now=now)
        save_state(folder / "status.json", {"checked_at": now.isoformat(), **result})
        return result
