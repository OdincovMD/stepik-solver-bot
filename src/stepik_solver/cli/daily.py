"""Daily audited course selection; authorization requires a real verified target day."""
import argparse
import json
import os
import sys
from pathlib import Path

from stepik_solver.application.daily import authorize, read_plan, run_daily
from stepik_solver.domain.answers import SUPPORTED
from stepik_solver.infrastructure.config import DEFAULT_ENV, DEFAULT_STATE, load_env
from stepik_solver.integrations.llm.factory import configured_model
from stepik_solver.integrations.stepik import Stepik
from stepik_solver.shared.errors import safe_error


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--run", action="store_true")
    mode.add_argument("--authorize", action="store_true")
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV)
    parser.add_argument("--plan-file", type=Path, default=Path.home() / ".config/stepik-daily-bot/daily-plan.json")
    parser.add_argument("--prefer-course", type=int, action="append")
    parser.add_argument("--task-type", choices=sorted(SUPPORTED), action="append")
    args = parser.parse_args()
    try:
        load_env(args.env_file)
        expected = int(os.environ["STEPIK_EXPECTED_USER_ID"])
        target = int(os.getenv("DAILY_TARGET", "25"))
        if target <= 0:
            raise ValueError("daily_target_must_be_positive")
        state = Path(os.getenv("STATE_DIR", str(DEFAULT_STATE))) / "progress.json"
        api = Stepik(os.environ["STEPIK_CLIENT_ID"], os.environ["STEPIK_CLIENT_SECRET"])
        model = configured_model()
        if args.authorize:
            print(json.dumps(authorize(api, model, state, args.plan_file, expected, target,
                  set(args.task_type or ["choice"]), args.prefer_course)))
            return 0
        return run_daily(api, model, state, read_plan(args.plan_file), expected, target, args.env_file)
    except Exception as exc:
        print("daily_error: " + safe_error(exc), file=sys.stderr)
        return 1
