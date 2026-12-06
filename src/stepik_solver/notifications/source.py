"""Read-only adapter: solver journal/reports → notification facts."""
import fcntl
import json
import re
from pathlib import Path

from stepik_solver.domain.reporting import parse_time, summarize
from stepik_solver.infrastructure.journal import load_state

from .domain import DayFacts


def writer_active(root):
    for path in [Path(root) / ".lock", Path(root) / "daily-run/.lock"]:
        try:
            with path.open("r") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    return True
                fcntl.flock(lock, fcntl.LOCK_UN)
        except OSError:
            continue
    return False


def read_day(root, day, target, expected_account, *, running=False):
    root = Path(root)
    try:
        if not (root / "progress.json").exists():
            return DayFacts(day, target, 0, 0, running=running)
        state = load_state(root / "progress.json")
        if state.get("account") != expected_account:
            raise ValueError("notification_account_mismatch")
        summary = summarize(state, day.isoformat(), target)
        unresolved = sum(j.get("phase") == "sending" and j.get("day") == day.isoformat()
                         for j in state["jobs"].values())
        candidates = set((root / "reports").glob("daily-" + day.isoformat() + "T*.json"))
        latest = root / "reports/daily-latest.json"
        if latest.exists():
            candidates.add(latest)
        reports = []
        for path in candidates:
            report = json.loads(path.read_text())
            if report.get("utc_day") != day.isoformat():
                continue
            if (report.get("mode") != "daily" or report.get("account", expected_account) != expected_account
                    or report.get("target") != target):
                raise ValueError("notification_report_mismatch")
            if not report.get("finished_at"):
                continue
            started, finished = parse_time(report["started_at"]), parse_time(report["finished_at"])
            if started.date() != day or finished < started:
                raise ValueError("notification_report_time_invalid")
            reports.append(report)
        report = max(reports, key=lambda x: parse_time(x["started_at"])) if reports else {}
        reason = report.get("stop_reason", "")
        if not isinstance(reason, str) or not re.fullmatch(r"[a-z_0-9]*", reason):
            reason = "unclassified_error"
        return DayFacts(day, target, summary["accepted"],
            summary["confirmed_submissions"] if summary["submission_count_exact"] else None,
            unresolved, bool(report), reason, running)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        # Never pass parser errors, task text or paths into a Telegram message.
        return DayFacts(day, target, 0, None, running=running, source_error="state_or_report_unavailable")
