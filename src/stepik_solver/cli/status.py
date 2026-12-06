"""Read-only calendar/day verification. Never creates attempts or submits answers."""
import argparse
import json
import subprocess
from datetime import datetime, timezone
from datetime import time as daytime
from pathlib import Path

from stepik_solver.application.verification import verify
from stepik_solver.domain.reporting import summarize
from stepik_solver.infrastructure.config import DEFAULT_ENV, DEFAULT_STATE, read_env
from stepik_solver.infrastructure.journal import load_state, save_state
from stepik_solver.integrations.stepik import Stepik
from stepik_solver.shared.clock import utcnow
from stepik_solver.shared.errors import safe_error


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--day", required=True, type=lambda v: datetime.strptime(v, "%Y-%m-%d").date())
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV)
    parser.add_argument("--verify", action="store_true", help="Recheck saved correct results through GET only")
    args = parser.parse_args()
    try:
        values = read_env(args.env_file)
        root = Path(values.get("STATE_DIR", str(DEFAULT_STATE)))
        state = load_state(root / "progress.json")
        day = args.day.isoformat()
        result = summarize(state, day, int(values.get("DAILY_TARGET", "25")))
        due = datetime.combine(args.day, daytime(5), tzinfo=timezone.utc)
        result["calendar_status"] = "not_yet_due" if utcnow() < due else "due_or_elapsed"
        if utcnow() < due:
            result["shortfall"] = None
        result["timer"] = subprocess.run(["systemctl", "show", "stepik-daily-bot.timer",
            "-p", "ActiveState", "-p", "UnitFileState", "-p", "LastTriggerUSec", "-p", "NextElapseUSecRealtime"],
            capture_output=True, text=True, check=True).stdout.strip().splitlines()
        reports = []
        for path in (root / "reports").glob("daily-*.json"):
            report = json.loads(path.read_text())
            if report.get("utc_day") == day:
                reports.append(report)
        if reports:
            report = max(reports, key=lambda r: r["started_at"])
            result["daily_run"] = {k: report.get(k) for k in ["started_at", "finished_at", "stop_reason", "submissions_sent", "timings"]}
        if args.verify and utcnow() >= due:
            api = Stepik(values["STEPIK_CLIENT_ID"], values["STEPIK_CLIENT_SECRET"])
            result["live_verified"] = verify(api, state, day, int(values["STEPIK_EXPECTED_USER_ID"]))
            result["verification_stepik_api"] = api.metrics_snapshot()
        result["checked_at"] = utcnow().isoformat()
        save_state(root / "reports" / ("day-check-" + day + ".json"), result)
        print(json.dumps(result))
        return 0
    except Exception as exc:
        print("daily_status_error: " + safe_error(exc))
        return 1
