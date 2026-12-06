"""Save your own external-monitor URLs with hidden input. No pings or timer changes."""
import argparse
import getpass
import json
import sys
import warnings
from pathlib import Path

from stepik_solver.infrastructure.config import DEFAULT_ENV, private_text, read_env
from stepik_solver.monitoring.configuration import DEFAULT_MONITOR, validate
from stepik_solver.shared.clock import utcnow


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", type=Path, default=DEFAULT_MONITOR)
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV)
    parser.add_argument("--deadline-utc", default="18:00")
    parser.add_argument("--provider", choices=["healthchecks", "tuna"], default="healthchecks")
    parser.add_argument("--use-llm-proxy", action="store_true")
    args = parser.parse_args()
    try:
        if not sys.stdin.isatty():
            raise ValueError()
        if args.settings.exists() or args.settings.is_symlink():
            print("monitor_configuration_error: existing_settings_preserved")
            return 1
        warnings.simplefilter("error", getpass.GetPassWarning)
        settings = {"version": 1, "provider": args.provider,
            "host_ping_url": getpass.getpass("Host check Ping URL (hidden): ").strip(),
            "daily_ping_url": getpass.getpass("Daily goal check Ping URL (hidden): ").strip(),
            "enabled_from": utcnow().date().isoformat(), "deadline_utc": args.deadline_utc}
        if args.use_llm_proxy:
            proxy = read_env(args.env_file).get("LLM_PROXY_URL")
            if not proxy:
                raise ValueError()
            settings["proxy_url"] = proxy
        validate(settings)
        private_text(args.settings, json.dumps(settings, indent=2) + "\n", replace=False)
        print(json.dumps({"configured": True, "pings_sent": 0, "timer_enabled": False}))
        return 0
    except (Exception, KeyboardInterrupt):
        print("monitor_configuration_error: settings_not_saved_check_hidden_input")
        return 1
