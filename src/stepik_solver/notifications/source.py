"""Read-only adapter: solver journal/reports → notification facts."""
import fcntl
import json
import re
from pathlib import Path

from stepik_solver.domain.reporting import parse_time, summarize
from stepik_solver.domain.model_routing import LABELS
from stepik_solver.infrastructure.journal import load_state

from .domain import DayFacts, Event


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
        native = {proof.get('model_digest'): p for p, proof in state.get('routing_authorization', {}).get('provider_proofs', {}).items()
                  if p in LABELS}
        jobs = list(state['jobs'].values()) + [j for history in state.get('job_history', {}).values() for j in history]
        used = {j.get('inference_provider') or native.get(j.get('provider_model_digest', j.get('model_digest')))
                for j in jobs if j.get('day') == day.isoformat()}
        models = tuple(LABELS[p] for p in LABELS if p in used)
        return DayFacts(day, target, summary["accepted"],
            summary["confirmed_submissions"] if summary["submission_count_exact"] else None,
            unresolved, bool(report), reason, running, models=models)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        # Never pass parser errors, task text or paths into a Telegram message.
        return DayFacts(day, target, 0, None, running=running, source_error="state_or_report_unavailable")


def read_model_events(root, day, expected_account):
    """Only fixed provider labels and validated timestamps reach a notification."""
    path = Path(root) / 'model-routing/status.json'
    if not path.exists():
        return []
    try:
        state = json.loads(path.read_text())
        if state.get('version') != 1 or state.get('account') != expected_account:
            raise ValueError()
        events = []
        for row in state['events']:
            at = parse_time(row['at'])
            if at.date() != day:
                continue
            if not re.fullmatch('[a-f0-9]{32}', row['id']):
                raise ValueError()
            provider, kind = row.get('provider'), row['kind']
            if kind == 'all_limited':
                text = '🚨 Лимит у всех LLM API; решения Stepik приостановлены.'
            elif provider in LABELS and kind == 'selected':
                previous = row.get('previous')
                text = ('🔄 Переключение LLM' if previous in LABELS and previous != provider else '🤖 Выбран LLM API')
                text += '\nДля следующих запросов: ' + LABELS[provider]
                if previous in LABELS and previous != provider:
                    text += '\nПредыдущий: ' + LABELS[previous]
            elif provider in LABELS and kind == 'limited':
                text = '⚠️ Лимит LLM API: ' + LABELS[provider]
                text += '\nПовторная проверка не раньше: ' + parse_time(row['until']).isoformat()
            else:
                raise ValueError()
            events.append(Event('routing:' + day.isoformat() + ':' + row['id'], text + '\nUTC: ' + at.isoformat()))
        return events
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return [Event('routing:' + day.isoformat() + ':unavailable', '⚠️ Не удалось прочитать состояние переключения LLM API.')]
