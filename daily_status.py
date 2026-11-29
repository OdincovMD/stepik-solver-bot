"""Read-only calendar/day verification. Never creates attempts or submits answers."""
import argparse
import json
import subprocess
from datetime import datetime, time as daytime, timezone
from pathlib import Path

from bot import count_today, full_score, safe_error, utcnow
from config import DEFAULT_ENV, DEFAULT_STATE, read_env
from stepik import Stepik, is_solved, parse_time
from storage import load_state, save_state


def summarize(state, day, target):
    jobs = list(state["jobs"].values()) + [j for values in state.get("job_history", {}).values() for j in values]
    intents, submissions = set(), set()
    for job in jobs:
        sent = job.get("sent_at")
        if not sent or parse_time(sent).date().isoformat() != day:
            continue
        intents.add((job.get("attempt_id"), sent))
        if job.get("submission_id"):
            submissions.add(job["submission_id"])
    accepted = count_today(state, day)
    return {"utc_day": day, "accepted": accepted, "target": target, "shortfall": max(0, target - accepted),
            "post_intents": len(intents), "confirmed_submissions": len(submissions),
            "submission_count_exact": len(intents) == len(submissions),
            "unresolved_count": sum(j.get("phase") == "sending" for j in state["jobs"].values())}


def verify(api, state, day, expected):
    api.read_only = True
    if api.identity() != expected or state.get("account") != expected:
        raise ValueError("unexpected_oauth_account")
    checked = 0
    for sid, solved in state["solved"].items():
        if not solved.get("verified") or solved.get("date") != day:
            continue
        job = state["jobs"].get(sid, {})
        result = api.verdict(solved["submission_id"])
        if (job.get("type") != "choice" or result.get("id") != solved["submission_id"]
                or result.get("attempt") != job.get("attempt_id") or not full_score(result)
                or parse_time(result.get("time")).date().isoformat() != day
                or parse_time(result.get("time")) != parse_time(solved.get("server_time"))
                or parse_time(result.get("time")) > utcnow()):
            raise ValueError("daily_live_verdict_mismatch")
        api.existing_attempt(job["attempt_id"], int(sid))
        step = api.step(int(sid))
        if step.get("block", {}).get("name") != "choice" or is_solved(step, api) is not True:
            raise ValueError("daily_live_progress_mismatch")
        checked += 1
    if api.identity() != expected:
        raise ValueError("oauth_identity_changed")
    return checked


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


if __name__ == "__main__":
    raise SystemExit(main())
