"""Read private daily authorization plans without changing them."""
import json
import stat
from pathlib import Path

from stepik_solver.domain.answers import SUPPORTED


def read_plan(path):
    path = Path(path)
    if path.is_symlink() or stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise ValueError("daily_plan_must_be_private")
    plan = json.loads(path.read_text())
    if (plan.get("version") != 1 or plan.get("scope_policy") != "own_enrolled_courses"
            or not plan.get("task_types") or not set(plan["task_types"]) <= SUPPORTED):
        raise ValueError("invalid_daily_plan")
    return plan
