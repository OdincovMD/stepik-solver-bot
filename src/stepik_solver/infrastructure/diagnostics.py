"""Diagnostic probes over existing config, journal and read-only service clients."""
import json
import re
import socket
from datetime import time, timezone
from pathlib import Path
from urllib.parse import urlsplit

from stepik_solver.domain.diagnostics import Check
from stepik_solver.domain.progress import daily_authorized
from stepik_solver.infrastructure.config import DEFAULT_STATE, read_env
from stepik_solver.infrastructure.journal import load_state
from stepik_solver.infrastructure.plans import read_plan
from stepik_solver.integrations.diagnostic_http import DiagnosticSession
from stepik_solver.integrations.llm.groq import BASE, MODEL, GroqModel
from stepik_solver.integrations.llm.local import LOCAL, ChatModel
from stepik_solver.integrations.stepik import Stepik
from stepik_solver.integrations.systemd import unit_status
from stepik_solver.integrations.telegram import Telegram
from stepik_solver.notifications.configuration import DEFAULT_SETTINGS, load_settings
from stepik_solver.notifications.source import read_day, writer_active
from stepik_solver.shared.clock import parse_time
from stepik_solver.shared.serialization import digest


def probes(env_file, *, now, offline=False, telegram_settings=DEFAULT_SETTINGS,
           monitor_settings=None,
           api_factory=Stepik, groq_factory=GroqModel, telegram_factory=Telegram,
           systemd=unit_status):
    context = {}
    monitor_settings = Path(monitor_settings or Path(env_file).parent / "monitor.json")

    def check(name, status, code, **details):
        return Check(name, status, code, details)

    def configuration():
        values = read_env(env_file)
        if not values:
            return check("configuration", "error", "configuration_missing")
        if (not values.get("STEPIK_CLIENT_ID") or not values.get("STEPIK_CLIENT_SECRET")
                or int(values.get("STEPIK_EXPECTED_USER_ID", "0")) <= 0
                or not 1 <= int(values.get("DAILY_TARGET", "25")) <= 100):
            return check("configuration", "error", "configuration_invalid")
        context.update(values=values, root=Path(values.get("STATE_DIR", str(DEFAULT_STATE))),
                       account=int(values["STEPIK_EXPECTED_USER_ID"]),
                       target=int(values.get("DAILY_TARGET", "25")))
        return check("configuration", "ok", "private_configuration_valid")

    def proxy():
        value = context["values"].get("LLM_PROXY_URL")
        if not value:
            return check("proxy", "ok", "direct_https")
        if not re.fullmatch(r"(?:http|socks5h)://127\.0\.0\.1:[0-9]{1,5}", value):
            return check("proxy", "error", "proxy_invalid")
        address = urlsplit(value)
        with socket.create_connection((address.hostname, address.port), timeout=3):
            pass
        return check("proxy", "ok", "loopback_listener_reachable")

    def journal():
        path = context["root"] / "progress.json"
        if not path.exists():
            return check("journal", "warn", "journal_not_created")
        state = load_state(path)
        if state.get("account") != context["account"]:
            return check("journal", "error", "journal_account_mismatch")
        context["state"] = state
        count = sum(j.get("phase") == "sending" for j in state["jobs"].values())
        active = writer_active(context["root"])
        return check("journal", "warn" if count and active else "error" if count else "ok",
                     "write_in_progress" if count and active else "unresolved_submission" if count else "journal_valid",
                     unresolved=count, writer_active=active)

    def plan():
        path = Path(env_file).parent / "daily-plan.json"
        if not path.exists():
            return check("daily_plan", "skip", "daily_not_authorized")
        current = read_plan(path)
        context["plan"] = current
        valid = (current["account"] == context["account"] and current["target"] == context["target"]
                 and daily_authorized(context["state"], context["account"], current["model_digest"],
                                      context["target"], set(current["task_types"])))
        return check("daily_plan", "ok" if valid else "error",
                     "daily_authorization_valid" if valid else "daily_authorization_invalid",
                     target=context["target"], task_types=current["task_types"])

    def day():
        if "plan" not in context:
            return check("today", "skip", "daily_not_authorized")
        facts = read_day(context["root"], now.date(), context["target"], context["account"],
                         running=writer_active(context["root"]))
        details = dict(utc_day=now.date().isoformat(), accepted=facts.accepted,
                       target=facts.target, unresolved=facts.unresolved, has_report=facts.has_report)
        if facts.source_error:
            return check("today", "error", "state_or_report_unavailable")
        if facts.running:
            return check("today", "ok", "writer_running", **details)
        if not facts.has_report:
            due = now.combine(now.date(), time(5), tzinfo=timezone.utc)
            return check("today", "ok" if now < due else "error",
                         "not_yet_due" if now < due else "daily_report_missing", **details)
        success = (facts.accepted >= facts.target and facts.unresolved == 0
                   and facts.reason in {"target_reached", "target_already_reached"})
        return check("today", "ok" if success else "error",
                     "daily_target_confirmed_in_journal" if success else "daily_target_or_run_failed", **details)

    def stepik():
        values = context["values"]
        api = api_factory(values["STEPIK_CLIENT_ID"], values["STEPIK_CLIENT_SECRET"], session=DiagnosticSession())
        api.read_only = True
        valid = api.identity() == context["account"]
        return check("stepik", "ok" if valid else "error",
                     "oauth_account_matches" if valid else "oauth_account_mismatch")

    def model():
        values = context["values"]
        if values.get('LLM_PROVIDER') == 'priority':
            from stepik_solver.integrations.llm.factory import configured_model
            obj = configured_model(values, read_only=True)
            identity = obj.preflight()
            plan = context.get('plan')
            if plan and identity.get('digest') != plan['model_digest']:
                return check('model', 'error', 'model_binding_changed')
            return check('model', 'ok', 'priority_authenticated_model_available',
                         order=['cloudflare', 'groq'])
        if values.get("LLM_PROVIDER") == "cloudflare":
            from stepik_solver.integrations.llm.cloudflare import (
                DEFAULT_CONFIG,
                CloudflareModel,
            )
            from stepik_solver.integrations.llm.cloudflare import MODEL as CF_MODEL
            obj = CloudflareModel(values.get("LLM_MODEL", CF_MODEL),
                config_file=values.get("LLM_API_KEY_FILE", DEFAULT_CONFIG), base_url=values.get("LLM_BASE_URL"),
                max_tokens=int(values.get("LLM_MAX_TOKENS", "4096")), proxy_url=values.get("LLM_PROXY_URL"),
                session=DiagnosticSession(), timeout=15)
            identity = obj.preflight()
            plan = context.get("plan")
            if plan and identity.get("digest") != plan["model_digest"]:
                return check("model", "error", "model_binding_changed")
            return check("model", "ok", "cloudflare_authenticated_model_available")
        if values.get("LLM_PROVIDER", "local") == "groq":
            obj = groq_factory(values.get("LLM_MODEL", MODEL), base_url=values.get("LLM_BASE_URL", BASE),
                key_file=values.get("LLM_API_KEY_FILE"), max_tokens=int(values.get("LLM_MAX_TOKENS", "4096")),
                proxy_url=values.get("LLM_PROXY_URL"), timeout=15, busy_seconds=0)
            identity = obj.preflight()  # GET /models; never generate a completion.
            plan = context.get("plan")
            if plan and identity.get("digest") != plan["model_digest"]:
                return check("model", "error", "model_binding_changed")
            return check("model", "ok", "groq_authenticated_model_available")
        obj = ChatModel(values.get("LLM_MODEL", "raspberry-llm"), base_url=values.get("LLM_BASE_URL", LOCAL),
                        key_file=values.get("LLM_API_KEY_FILE"), session=DiagnosticSession())
        # Local preflight hashes weights and may write a cache; doctor only reads /models.
        response = obj.session.get(obj.base + "/models", headers=obj.headers(),
                                   timeout=(5, 15), allow_redirects=False)
        try:
            if response.status_code != 200 or not any(x.get("id") == obj.model for x in response.json()["data"]):
                return check("model", "error", "local_model_unavailable")
        finally:
            response.close()
        return check("model", "warn", "local_endpoint_authenticated_binding_not_rehashed")

    def telegram():
        if not Path(telegram_settings).exists():
            return check("telegram", "skip", "not_configured")
        settings = load_settings(telegram_settings)
        sender = telegram_factory(settings["token_file"], settings.get("proxy_url"), session=DiagnosticSession())
        bot = sender.call("getMe")
        chat = sender.call("getChat", {"chat_id": settings["chat_id"]})
        valid = (bot.get("id") == settings["bot_id"] and chat.get("id") == settings["chat_id"]
                 and chat.get("type") == "private")
        return check("telegram", "ok" if valid else "error",
                     "bot_and_private_chat_verified" if valid else "telegram_identity_mismatch")

    def timers():
        units = ["stepik-daily-bot"] if "plan" in context else []
        if Path(telegram_settings).exists():
            units += ["stepik-notify", "stepik-watchdog"]
        if monitor_settings.exists():
            units += ["stepik-heartbeat"]
        if not units:
            return check("timers", "skip", "no_scheduled_features_configured")
        details, healthy = {}, True
        for unit in units:
            status = systemd(unit + ".timer")
            good = status.get("ActiveState") == "active" and status.get("UnitFileState") in {"enabled", "enabled-runtime"}
            healthy = healthy and good
            details[unit] = {"active": status.get("ActiveState") == "active",
                             "enabled": status.get("UnitFileState") in {"enabled", "enabled-runtime"}}
            next_time = status.get("NextElapseUSecRealtime", "")
            if re.fullmatch(r"[A-Za-z0-9 :+./_-]{0,100}", next_time):
                details[unit]["next_elapse"] = next_time
        return check("timers", "ok" if healthy else "warn",
                     "configured_timers_enabled" if healthy else "timer_inactive_or_disabled", units=details)

    def delivery():
        if not Path(telegram_settings).exists():
            return check("notification_delivery", "skip", "not_configured")
        path = context["root"] / "notifications/status.json"
        if not path.exists():
            return check("notification_delivery", "warn", "delivery_not_started")
        status = json.loads(path.read_text())
        age = (now - parse_time(status["checked_at"])).total_seconds()
        pending = status["pending"]
        if type(pending) is not int or pending < 0:
            raise ValueError()
        good = pending == 0 and 0 <= age < 900
        return check("notification_delivery", "ok" if good else "warn",
                     "delivery_queue_current_and_empty" if good else "pending_delivery_or_stale_poller",
                     pending=pending)

    def external():
        if not monitor_settings.exists():
            return check("external_monitor", "skip", "not_configured")
        from stepik_solver.monitoring.configuration import load_settings as load_monitor
        settings = load_monitor(monitor_settings)
        path = context["root"] / "monitoring/status.json"
        if not path.exists():
            return check("external_monitor", "warn", "external_monitor_not_activated")
        status = json.loads(path.read_text())
        age = (now - parse_time(status["checked_at"])).total_seconds()
        good = (status.get("settings_digest") == digest(settings) and 0 <= age < 600
                and all(status.get(k, {}).get("status") == "ok" for k in ["host", "daily"]))
        if (status.get("settings_digest") == digest(settings)
                and 0 <= age < 600 and status.get("host", {}).get("status") == "ok"
                and status.get("daily", {}).get("status") == "waiting"):
            return check("external_monitor", "ok", "external_host_current_daily_confirmation_not_due")
        if not good:
            return check("external_monitor", "error", "external_ping_missing_failed_or_stale")
        healthy = status["daily"].get("signal") == "success"
        return check("external_monitor", "ok" if healthy else "error",
                     "external_signals_acknowledged" if healthy else "external_daily_failure_signalled")

    result = [("configuration", configuration)]
    for name, func in [("proxy", proxy), ("journal", journal), ("daily_plan", plan), ("today", day),
                       ("stepik", stepik), ("model", model), ("telegram", telegram), ("timers", timers)]:
        def guarded(name=name, func=func):
            if "values" not in context:
                return check(name, "skip", "configuration_unavailable")
            if offline and name in {"proxy", "stepik", "model", "telegram"}:
                return check(name, "skip", "offline_mode")
            return func()
        result.append((name, guarded))
    result += [("notification_delivery", lambda: delivery() if "values" in context else
                check("notification_delivery", "skip", "configuration_unavailable")),
               ("external_monitor", lambda: external() if "values" in context else
                check("external_monitor", "skip", "configuration_unavailable"))]
    return result
