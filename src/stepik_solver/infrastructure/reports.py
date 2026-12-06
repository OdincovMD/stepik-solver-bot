"""Private, immutable report names for one worker invocation; no shared-latest reads."""
import re
from pathlib import Path

from stepik_solver.infrastructure.journal import save_state


def run_report_path(root, run_id):
    if not isinstance(run_id, str) or not re.fullmatch(r"[0-9a-f]{32}", run_id):
        raise ValueError("invalid_worker_run_id")
    return Path(root) / "reports" / "runs" / (run_id + ".json")


def publish_report(root, report, run_id=None):
    if run_id is not None:
        report["run_id"] = run_id
        save_state(run_report_path(root, run_id), report)
