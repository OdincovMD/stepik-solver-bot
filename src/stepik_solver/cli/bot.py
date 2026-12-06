"""Daily local Stepik practice. Default mode is a read-only inventory."""
import argparse
import json
import os
import sys
from pathlib import Path

from stepik_solver.application.solving import run
from stepik_solver.domain.answers import SUPPORTED
from stepik_solver.domain.progress import count_today
from stepik_solver.infrastructure.config import DEFAULT_ENV, DEFAULT_STATE, load_env
from stepik_solver.infrastructure.journal import load_state, save_state, state_lock
from stepik_solver.integrations.llm.factory import configured_model
from stepik_solver.integrations.stepik import Stepik
from stepik_solver.shared.clock import utcnow
from stepik_solver.shared.errors import safe_error


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV)
    parser.add_argument("--run-id", help="Unique private worker report ID")
    parser.add_argument("--audit-report", type=Path, help="Exact complete audit authorizing this invocation")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--dry-run", action="store_true", help="GET-only inventory; default")
    modes.add_argument("--submit", action="store_true", help="Submit answers, up to the UTC daily target")
    modes.add_argument("--canary", action="store_true", help="At most ONE submission; verify full score and progress")
    modes.add_argument("--trial", action="store_true", help="At most THREE answer POSTs after a verified canary")
    modes.add_argument("--approve-canary", action="store_true", help="Record your visual verification in an interactive Pi terminal")
    modes.add_argument("--check-account", action="store_true", help="Read OAuth account id only")
    modes.add_argument("--reconcile", action="store_true", help="Recover pending verdicts without creating attempts or sending answers")
    modes.add_argument("--report", action="store_true", help="Print last saved report without network")
    parser.add_argument("--require-canary", action="store_true")
    parser.add_argument("--require-trial", action="store_true")
    parser.add_argument("--max-submissions", type=int, default=100)
    parser.add_argument("--max-candidates", type=int, default=100)
    parser.add_argument("--max-steps", type=int, default=10000)
    parser.add_argument("--max-runtime", type=int, default=39600)
    parser.add_argument("--restart-audit", action="store_true", help="Discard read-only cursors for this account, keeping verified old correct exclusions")
    parser.add_argument("--course-id", action="append", type=int, help="Explicit course scope for read-only audit and canary/trial")
    parser.add_argument("--step-id", type=int, help="Select exactly one audited step; canary mode only")
    parser.add_argument("--task-type", action="append", choices=sorted(SUPPORTED), help="Narrow the audited candidates to validated task types")
    parser.add_argument("--resume-generation", action="store_true", help="One retry of a never-submitted canary rejected locally as invalid_choices; same attempt only")
    parser.add_argument("--retry-wrong", action="store_true", help="Explicit single canary POST after a fully verified wrong; same selected task, prior verdict given to LLM")
    parser.add_argument("--lesson-context", action="store_true", help="Ground an explicit wrong retry in earlier theory of the same lesson")
    parser.add_argument("--resume-review", action="store_true", help="Bounded generation retry of a reviewed canary that has never sent a POST")
    args = parser.parse_args()
    if (args.resume_generation or args.retry_wrong) and not (args.canary and args.step_id and args.course_id and len(args.course_id) == 1):
        parser.error("retry requires --canary, one --course-id and --step-id")
    if args.resume_generation and args.retry_wrong:
        parser.error("retry modes are mutually exclusive")
    try:
        load_env(args.env_file)
        state_path = Path(os.getenv("STATE_DIR", str(DEFAULT_STATE))) / "progress.json"
        if args.run_id:
            from stepik_solver.infrastructure.reports import run_report_path
            if run_report_path(state_path.parent, args.run_id).exists():
                raise ValueError("worker_run_id_already_used")
        if args.approve_canary:
            if not sys.stdin.isatty():
                raise ValueError("interactive_pi_terminal_required")
            with state_lock(state_path.parent):
                state = load_state(state_path)
                marker = state.get("canary", {})
                if not marker.get("submission_id"):
                    raise ValueError("verified_canary_required")
                print("Check Stepik step", marker["step"], "submission", marker["submission_id"])
                if input("After checking full acceptance in Stepik, type the submission ID: ").strip() != str(marker["submission_id"]):
                    raise ValueError("verification_not_recorded")
                marker["user_verified"] = True
                save_state(state_path, state)
            return 0
        if args.report:
            report = json.loads((state_path.parent / "reports/latest.json").read_text())
            state = load_state(state_path)
            report["current_utc_day"] = utcnow().date().isoformat()
            report["current_accepted"] = count_today(state, report["current_utc_day"])
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return
        client, secret = os.getenv("STEPIK_CLIENT_ID"), os.getenv("STEPIK_CLIENT_SECRET")
        if not client or not secret or client == "replace_me" or secret == "replace_me":
            raise ValueError("local_oauth_credentials_required")
        api = Stepik(client, secret)
        if args.check_account:
            identity = api.identity()
            if identity != int(os.getenv("STEPIK_EXPECTED_USER_ID", "0")):
                raise ValueError("unexpected_oauth_account")
            print("OAuth account id:", identity)
            return
        target = int(os.getenv("DAILY_TARGET", "25"))
        expected = os.getenv("STEPIK_EXPECTED_USER_ID")
        expected = int(expected) if expected else None
        if min(target, args.max_submissions, args.max_candidates, args.max_steps, args.max_runtime) <= 0:
            raise ValueError("limits_must_be_positive")
        dry_run = not (args.submit or args.canary or args.trial or args.reconcile)
        if args.course_id and not (dry_run or args.canary or args.trial or args.submit):
            raise ValueError("course_scope_only_for_audit_and_trials")
        if args.step_id is not None and (not args.canary or args.step_id <= 0):
            raise ValueError("step_selection_only_for_canary")
        if args.task_type and args.reconcile:
            raise ValueError("task_type_filter_not_for_reconciliation")
        if dry_run:
            from stepik_solver.application.inventory import run_inventory
            report = run_inventory(
                api, state_path, expected_user=expected, target=target, max_steps=args.max_steps,
                max_candidates=args.max_candidates, max_runtime=args.max_runtime, restart=args.restart_audit,
                course_ids=args.course_id, run_id=args.run_id, task_types=set(args.task_type) if args.task_type else None)
            return 0 if report["inventory_complete"] else 3
        solver = configured_model()
        audited_candidates = None
        if not dry_run and not args.reconcile:
            audit_path = args.audit_report or state_path.parent / "reports/latest-dry-run.json"
            if not audit_path.exists():
                raise ValueError("read_only_account_audit_required")
            audit = json.loads(audit_path.read_text())
            from stepik_solver.domain.inventory import validate_inventory
            validate_inventory(audit, expected, args.course_id, now=utcnow(), step_id=args.step_id, task_types=args.task_type)
            audited_candidates = {x["step"] for x in audit.get("items", []) if x.get("reason") == "candidate_dataset_not_checked"
                                  and (not args.task_type or x.get("type") in args.task_type)}
            if args.step_id is not None:
                audited_candidates = {args.step_id}
        result = run(api, solver, state_path, target, dry_run,
                     max_submissions=args.max_submissions, max_candidates=args.max_candidates,
                     max_steps=args.max_steps, max_runtime=args.max_runtime, expected_user=expected,
                     canary=args.canary, require_canary=args.require_canary, trial=args.trial,
                     require_trial=args.submit or args.require_trial,
                     recover_only=args.reconcile, check_model=True, course_ids=args.course_id,
                     candidate_step_ids=audited_candidates, resume_generation=args.resume_generation,
                     retry_wrong=args.retry_wrong, use_lesson_context=args.lesson_context, resume_review=args.resume_review,
                     task_types=set(args.task_type) if args.task_type else None, run_id=args.run_id)
        from stepik_solver.infrastructure.reports import run_report_path
        result_path = run_report_path(state_path.parent, args.run_id) if args.run_id else state_path.parent / "reports/latest.json"
        last = json.loads(result_path.read_text())
        if last["stop_reason"] in {"unresolved_submission", "api_access_or_rate_limit", "model_access_or_rate_limit"}:
            return 3
        if args.reconcile:
            return 0
        if args.canary:
            marker = load_state(state_path).get("canary", {})
            return 0 if marker.get("account") == expected and marker.get("model_digest") == last.get("model", {}).get("digest") else 2
        if args.trial:
            return 0 if len(load_state(state_path).get("trial", {}).get("steps", {})) >= 3 else 2
        if not dry_run and result < target:
            return 2
        return 0
    except KeyboardInterrupt:
        print("interrupted_recovery_on_next_run", file=sys.stderr)
        return 130
    except Exception as exc:
        print("bot_error: " + safe_error(exc), file=sys.stderr)
        return 1


def entry():
    import signal

    def stop(signum, frame):
        raise KeyboardInterrupt()

    signal.signal(signal.SIGTERM, stop)
    return main()
