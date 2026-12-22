"""Durable notification delivery. Confirmed events deduplicate; lost ACKs may duplicate."""
from datetime import date, datetime, timedelta

from stepik_solver.infrastructure.journal import save_state

from .ports import DeliveryError, MessageSender


def dispatch(path, state, events, sender: MessageSender, chat_id, *, now):
    queued = state.setdefault("events", {})
    for event in events:
        try:
            date.fromisoformat(event.key.split(':', 1)[0])
            daily_snapshot = True
        except ValueError:
            daily_snapshot = False
        # A recovered day supersedes an undelivered alarm about an earlier snapshot.
        for key, item in queued.items():
            if daily_snapshot and key != event.key and key.split(":", 1)[0] == event.key.split(":", 1)[0] and item["status"] == "pending":
                item["status"] = "superseded"
        queued.setdefault(event.key, {"text": event.text, "status": "pending", "attempts": 0})
        if queued[event.key]["status"] == "superseded":
            queued[event.key].update(status="pending", text=event.text)
    save_state(path, state)
    sent = failed = 0
    if state.get("retry_not_before") and now < datetime.fromisoformat(state["retry_not_before"]):
        return {"sent": 0, "failed": 0, "pending": sum(i["status"] == "pending" for i in queued.values())}
    for key, item in queued.items():
        if item["status"] in {"sent", "superseded"}:
            continue
        if item.get("next_attempt_at") and now < datetime.fromisoformat(item["next_attempt_at"]):
            continue
        if sent + failed >= 4:
            break
        item["attempts"] += 1
        item["last_attempt_at"] = now.isoformat()
        save_state(path, state)
        try:
            item["message_id"] = sender.send(chat_id, item["text"])
        except DeliveryError as exc:
            # Only this adapter's fixed codes are safe; never third-party URL errors.
            import re
            code = str(exc)
            item["last_error"] = code if re.fullmatch(r"telegram_[a-z_0-9]+", code) else "telegram_delivery_failed"
            if exc.retry_after:
                item["next_attempt_at"] = (now + timedelta(seconds=exc.retry_after)).isoformat()
                state["retry_not_before"] = item["next_attempt_at"]
            failed += 1
        else:
            item.update(status="sent", sent_at=now.isoformat())
            item.pop("last_error", None)
            item.pop("next_attempt_at", None)
            sent += 1
        save_state(path, state)
        if item.get("last_error") == "telegram_http_429":
            break
    return {"sent": sent, "failed": failed, "pending": sum(i["status"] == "pending" for i in queued.values())}
