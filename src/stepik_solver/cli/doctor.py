"""Read-only health checks; no answers, model generation or test messages."""
import argparse
import json
from pathlib import Path

from stepik_solver.application.diagnostics import diagnose
from stepik_solver.infrastructure.config import DEFAULT_ENV
from stepik_solver.infrastructure.diagnostics import probes
from stepik_solver.notifications.configuration import DEFAULT_SETTINGS
from stepik_solver.shared.clock import utcnow


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV)
    parser.add_argument("--telegram-settings", type=Path, default=DEFAULT_SETTINGS)
    parser.add_argument("--monitor-settings", type=Path)
    parser.add_argument("--offline", action="store_true", help="Skip all network checks")
    parser.add_argument("--json", action="store_true", help="Print only safe machine-readable results")
    args = parser.parse_args()
    result = diagnose(probes(args.env_file, now=utcnow(), offline=args.offline,
                             telegram_settings=args.telegram_settings,
                             monitor_settings=args.monitor_settings), offline=args.offline)
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        for item in result["checks"]:
            details = item["details"]
            counters = (f" ({details['accepted']}/{details['target']}, unresolved={details['unresolved']})"
                        if item["name"] == "today" and "accepted" in details else "")
            print(f"{item['status'].upper():5} {item['name']}: {item['code']}{counters}")
        print("Overall: " + result["status"])
    return {"ok": 0, "warn": 2, "error": 1}[result["status"]]
