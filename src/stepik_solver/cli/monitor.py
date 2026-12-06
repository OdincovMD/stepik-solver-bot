"""Send external liveness/goal signals without tasks, account IDs or logs."""
import argparse
import json
from pathlib import Path

from stepik_solver.infrastructure.config import DEFAULT_ENV, DEFAULT_STATE, read_env
from stepik_solver.integrations.tuna_monitors import TunaMonitors
from stepik_solver.monitoring.application import run
from stepik_solver.monitoring.configuration import DEFAULT_MONITOR, load_settings
from stepik_solver.monitoring.dashboard import export_status
from stepik_solver.shared.clock import utcnow


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV)
    parser.add_argument("--settings", type=Path, default=DEFAULT_MONITOR)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--once", action="store_true", help="Send both external check signals")
    modes.add_argument("--check", action="store_true", help="Validate local settings without sending a ping")
    modes.add_argument("--export-status", type=Path, help="Write a public read-only snapshot; send no external signals")
    args = parser.parse_args()
    try:
        if args.export_status:
            values = read_env(args.env_file)
            export_status(Path(values.get("STATE_DIR", str(DEFAULT_STATE))),
                int(values["STEPIK_EXPECTED_USER_ID"]), int(values.get("DAILY_TARGET", "25")),
                args.export_status, now=utcnow(), private_config=args.env_file.parent)
            print(json.dumps({"public_status_exported": True, "submissions_sent": 0, "pings_sent": 0}))
            return 0
        settings = load_settings(args.settings)
        if args.check:
            print(json.dumps({"configured": True, "provider": settings["provider"], "pings_sent": 0}))
            return 0
        values = read_env(args.env_file)
        result = run(settings, Path(values.get("STATE_DIR", str(DEFAULT_STATE))),
            int(values["STEPIK_EXPECTED_USER_ID"]), int(values.get("DAILY_TARGET", "25")),
            TunaMonitors(settings.get("proxy_url")), now=utcnow())
        # Keep settings digest private; it is only an installation proof.
        print(json.dumps({k: v for k, v in result.items() if k != "settings_digest"}))
        if result["host"]["status"] == "ok" and result["daily"]["status"] == "waiting":
            return 2
        return 0 if all(result[k]["status"] == "ok" for k in ["host", "daily"]) else 1
    except Exception:
        print("monitor_error: check_private_settings_or_connectivity")
        return 1
