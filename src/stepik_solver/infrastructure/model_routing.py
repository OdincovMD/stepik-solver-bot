"""Private provider references and durable quota/notification state."""

import json
import stat
import uuid
from pathlib import Path

from stepik_solver.domain.model_routing import ORDER, routing_identity
from stepik_solver.infrastructure.journal import save_state, state_lock

DEFAULT_ROUTING = Path.home() / ".config/stepik-daily-bot/routing.json"


def read_routing(path):
    path = Path(path)
    try:
        if path.is_symlink() or stat.S_IMODE(path.stat().st_mode) & 0o077:
            raise ValueError()
        config = json.loads(path.read_text())
        if (
            config["version"] != 1
            or config["order"] != list(ORDER)
            or type(config["account"]) is not int
            or config["account"] <= 0
        ):
            raise ValueError()
        routing_identity(config["identities"])
        for key in ("cloudflare_config", "groq_key"):
            if not Path(config[key]).is_absolute():
                raise ValueError()
        return config
    except (OSError, ValueError, TypeError, KeyError):
        raise ValueError("private_routing_configuration_invalid") from None


class RoutingStore:
    def __init__(self, root, account, binding):
        self.folder = Path(root) / "model-routing"
        self.path = self.folder / "status.json"
        self.account, self.binding = account, binding

    def read(self):
        if not self.path.exists():
            return {
                "version": 1,
                "account": self.account,
                "binding": self.binding,
                "cooldowns": {},
                "events": [],
                "active": None,
            }
        value = json.loads(self.path.read_text())
        if (
            value.get("version") != 1
            or value.get("account") != self.account
            or value.get("binding") != self.binding
        ):
            raise ValueError("routing_state_binding_mismatch")
        return value

    def cooling(self, now):
        from stepik_solver.shared.clock import parse_time

        state = self.read()
        return {p for p, until in state["cooldowns"].items() if now < parse_time(until)}

    def record(self, kind, now, provider=None, *, until=None):
        with state_lock(self.folder):
            state = self.read()
            previous = state.get("active")
            if kind == "limited":
                state["cooldowns"][provider] = until.isoformat()
            elif kind == "selected":
                if (
                    previous == provider
                    and state.get("active_day") == now.date().isoformat()
                ):
                    return
                state.update(active=provider, active_day=now.date().isoformat())
            elif (
                kind == "all_limited"
                and state.get("last_exhausted_day") == now.date().isoformat()
            ):
                return
            if kind == "all_limited":
                state["last_exhausted_day"] = now.date().isoformat()
            state["events"] = [
                e for e in state["events"] if (now.date().isoformat() <= e["at"][:10])
            ]
            state["events"].append(
                {
                    "id": uuid.uuid4().hex,
                    "kind": kind,
                    "at": now.isoformat(),
                    "provider": provider,
                    "previous": previous,
                    "until": until.isoformat() if until else None,
                }
            )
            save_state(self.path, state)
