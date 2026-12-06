"""Independent Tuna heartbeats: liveness every poll, genuine daily proofs at cron."""
import json
from datetime import date, timedelta

from stepik_solver.infrastructure.journal import save_state, state_lock
from stepik_solver.monitoring.domain import goal_signal, tuna_goal_stage
from stepik_solver.monitoring.ports import PingSender
from stepik_solver.notifications.source import read_day
from stepik_solver.shared.serialization import digest


def run(settings, root, account, target, sender: PingSender, *, now, facts_source=read_day):
    folder = root / "monitoring"
    binding = digest(settings)
    destination = {"account": account, "target": target}
    with state_lock(folder):
        path = folder / "tuna-delivery.json"
        state = json.loads(path.read_text()) if path.exists() else {
            "version": 1, "settings_digest": binding, "destination": destination, "days": {}}
        if (state.get("version") != 1 or state.get("settings_digest") != binding
                or state.get("destination") != destination or not isinstance(state.get("days"), dict)):
            raise ValueError("monitor_destination_changed")
        result = {"checked_at": now.isoformat(), "settings_digest": binding}
        try:
            sender.ping(settings["host_ping_url"])
            result["host"] = {"status": "ok", "signal": "success"}
        except Exception:
            result["host"] = {"status": "error", "code": "host_ping_failed"}
        try:
            facts = facts_source(root, now.date(), target, account)
            stage = tuna_goal_stage(facts, now=now, deadline_utc=settings["deadline_utc"])
            day = now.date().isoformat()
            if stage in {"early", "due"}:
                if state["days"].get(day) != stage:
                    sender.ping(settings["daily_ping_url"])
                    state["days"][day] = stage
                    save_state(path, state)
                result["daily"] = {"status": "ok", "signal": "success", "stage": stage}
            elif stage == "waiting":
                previous = facts_source(root, now.date() - timedelta(days=1), target, account)
                signal, reason = goal_signal(facts, previous, now=now,
                    enabled_from=date.fromisoformat(settings["enabled_from"]), deadline_utc=settings["deadline_utc"])
                result["daily"] = ({"status": "waiting", "signal": "not_due", "reason": "today_target_not_yet_confirmed"}
                                   if signal == "success" else
                                   {"status": "error", "signal": "missing_success", "reason": reason})
            else:
                # Tuna detects the missing scheduled success; a failure must never reset its clock.
                result["daily"] = {"status": "error", "signal": "missing_success", "reason": "today_target_not_confirmed"}
        except Exception:
            result["daily"] = {"status": "error", "code": "daily_proof_or_ping_failed"}
        save_state(folder / "status.json", result)
        return result
