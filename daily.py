"""Daily audited course selection; authorization requires a real verified target day."""
import argparse
import json
import os
import stat
import subprocess
import sys
import time
import uuid
from pathlib import Path

from audit import validate_inventory
from bot import can_start, count_today, daily_authorized, full_score, safe_error, utcnow
from config import DEFAULT_ENV, DEFAULT_STATE, load_env
from solver import SUPPORTED, configured_model
from stepik import Stepik, is_solved, parse_time
from storage import load_state, save_state, state_lock
from run_reports import run_report_path


def owned_course_order(owned_ids, preferred):
    owned_ids = list(dict.fromkeys(owned_ids))
    return list(dict.fromkeys([cid for cid in preferred if cid in owned_ids] + owned_ids))


def authorize(api, model, state_path, plan_path, expected, target, task_types, preferred=None):
    state_path = Path(state_path)
    with state_lock(state_path.parent):
        state = load_state(state_path)
        if api.identity() != expected or state.get("account") != expected:
            raise ValueError("unexpected_oauth_account")
        if any(j.get("phase") == "sending" for j in state["jobs"].values()):
            raise ValueError("unresolved_submission")
        identity = model.preflight()
        binding = identity["digest"]
        canary, trial = state.get("canary", {}), state.get("trial", {})
        if (canary.get("account") != expected or canary.get("model_digest") != binding
                or trial.get("account") != expected or trial.get("model_digest") != binding
                or len(trial.get("steps", {})) < 3):
            raise ValueError("native_canary_and_three_trial_solutions_required")
        day = utcnow().date().isoformat()
        proofs = []
        demonstrated_types = set()
        api.read_only = True
        for sid, solved in state["solved"].items():
            job = state["jobs"].get(sid, {})
            if (not solved.get("verified") or solved.get("date") != day
                    or job.get("model_digest") != binding or job.get("reason") != "accepted"
                    or job.get("type") not in task_types):
                continue
            result = api.verdict(solved["submission_id"])
            if (result.get("id") != solved["submission_id"] or result.get("attempt") != job.get("attempt_id")
                    or not full_score(result) or parse_time(result.get("time")).date().isoformat() != day
                    or parse_time(result.get("time")) != parse_time(solved.get("server_time"))
                    or parse_time(result.get("time")) > utcnow()):
                raise ValueError("daily_proof_verdict_changed")
            api.existing_attempt(job["attempt_id"], int(sid))
            step = api.step(int(sid))
            if step.get("block", {}).get("name") != job["type"] or is_solved(step, api) is not True:
                raise ValueError("daily_proof_progress_changed")
            proofs.append(result["id"])
            demonstrated_types.add(job["type"])
        if len(set(proofs)) < target:
            raise ValueError("verified_native_daily_target_required")
        if demonstrated_types != set(task_types):
            raise ValueError("daily_task_profile_not_demonstrated")
        owned = [c["id"] for c in api.courses()]
        if preferred is None:
            report = json.loads((state_path.parent / "reports/latest-dry-run.json").read_text())
            preferred = report.get("audit_scope", {}).get("course_ids", [])
        if not set(preferred) <= set(owned):
            raise ValueError("preferred_course_not_enrolled")
        if api.identity() != expected:
            raise ValueError("oauth_identity_changed_during_daily_authorization")
        plan = {"version": 1, "account": expected, "model_digest": binding, "target": target,
                "scope_policy": "own_enrolled_courses", "task_types": sorted(task_types),
                "preferred_courses": list(dict.fromkeys(preferred)), "authorized_at": utcnow().isoformat(),
                "authorization_source": "daily_request_after_verified_target", "proof_submissions": sorted(set(proofs))}
        save_state(plan_path, plan)
        state["daily_authorization"] = dict(plan)
        save_state(state_path, state)
        return {"authorized": True, "target": target, "verified_proofs": len(proofs),
                "task_types": sorted(task_types), "preferred_courses": preferred}


def read_plan(path):
    path = Path(path)
    if path.is_symlink() or stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise ValueError("daily_plan_must_be_private")
    plan = json.loads(path.read_text())
    if (plan.get("version") != 1 or plan.get("scope_policy") != "own_enrolled_courses"
            or not plan.get("task_types") or not set(plan["task_types"]) <= SUPPORTED):
        raise ValueError("invalid_daily_plan")
    return plan


def run_daily(api, model, state_path, plan, expected, target, env_file=DEFAULT_ENV,
              max_runtime=39600, max_candidates=100, child=None):
    state_path = Path(state_path)
    root = state_path.parent
    started = time.monotonic()
    day = utcnow().date().isoformat()
    report = {"mode": "daily", "account": expected, "started_at": utcnow().isoformat(), "utc_day": day,
              "target": target, "accepted": 0, "submissions_sent": 0, "submission_count_complete": True,
              "courses": [], "workers": [],
              "stop_reason": "inventory_exhausted"}
    if child is None:
        def child(args, timeout):
            return subprocess.run([sys.executable, "-u", str(Path(__file__).with_name("bot.py")),
                "--env-file", str(env_file), *args], timeout=timeout).returncode
    def remaining():
        return max(1, int(max_runtime - (time.monotonic() - started)))
    def worker(mode, args, timeout, course=None):
        run_id = uuid.uuid4().hex
        path = run_report_path(root, run_id)
        entry = {"run_id": run_id, "mode": mode, "course": course, "exit_code": None, "elapsed_seconds": 0}
        report["workers"].append(entry)
        at, wall = utcnow(), time.monotonic()
        if path.exists():
            raise ValueError("worker_report_path_already_exists")
        try:
            entry["exit_code"] = child([*args, "--run-id", run_id], timeout)
        except subprocess.TimeoutExpired:
            entry["error"] = "worker_timeout"
            raise ValueError("worker_timeout") from None
        finally:
            entry["elapsed_seconds"] = round(time.monotonic() - wall, 6)
        try:
            if path.is_symlink():
                raise ValueError("worker_report_symlink")
            data = json.loads(path.read_text())
        except FileNotFoundError:
            entry["error"] = "worker_report_missing"
            raise ValueError("worker_report_missing") from None
        except (OSError, ValueError):
            entry["error"] = "worker_report_invalid"
            raise ValueError("worker_report_invalid") from None
        try:
            valid = (isinstance(data, dict) and data.get("run_id") == run_id
                     and data.get("mode") == mode and data.get("account") == expected
                     and data.get("utc_day") == day and data.get("target") == target
                     and at <= parse_time(data.get("started_at")) <= parse_time(data.get("finished_at")) <= utcnow())
            if course is not None:
                valid = valid and data.get("audit_scope") == {"kind": "courses", "course_ids": [course]}
            if not valid:
                raise ValueError()
        except (ValueError, TypeError):
            entry["error"] = "worker_report_mismatch"
            raise ValueError("worker_report_mismatch") from None
        entry["stop_reason"] = data.get("stop_reason")
        entry["stepik_api"] = data.get("stepik_api", {})
        entry["model_seconds"] = data.get("model_seconds", 0)
        return entry["exit_code"], data, path
    with state_lock(root / "daily-run"):
        try:
            state = load_state(state_path)
            if api.identity() != expected or state.get("account") != expected or plan.get("account") != expected:
                raise ValueError("unexpected_oauth_account")
            identity = model.preflight()
            if (plan.get("model_digest") != identity["digest"] or plan.get("target") != target
                    or not daily_authorized(state, expected, identity["digest"], target, set(plan["task_types"]))):
                raise ValueError("daily_authorization_required_for_profile")
            reconciled, _, _ = worker("reconcile", ["--reconcile"], min(600, remaining()))
            state = load_state(state_path)
            if any(j.get("phase") == "sending" for j in state["jobs"].values()):
                raise ValueError("unresolved_submission")
            if reconciled != 0:
                raise ValueError("daily_reconciliation_failed")
            if count_today(state, day) >= target:
                report["stop_reason"] = "target_already_reached"
            else:
                api.read_only = True
                owned = api.course_ids() if isinstance(api, Stepik) else [c["id"] for c in api.courses()]
                courses = owned_course_order(owned, plan.get("preferred_courses", []))
                report["owned_courses"] = len(courses)
                for cid in courses:
                    state = load_state(state_path)
                    if count_today(state, day) >= target:
                        report["stop_reason"] = "target_reached"; break
                    if time.monotonic() - started >= max_runtime or not can_start(day, 1200):
                        report["stop_reason"] = "runtime_or_utc_boundary"; break
                    if sum(value == day for value in state["attempted"].values()) >= max_candidates:
                        report["stop_reason"] = "daily_attempt_limit"; break
                    limit = min(1800, remaining())
                    audit_args = ["--dry-run", "--course-id", str(cid), "--max-candidates", "100000",
                                  "--max-steps", "100000", "--max-runtime", str(limit)]
                    for kind in plan["task_types"]:
                        audit_args += ["--task-type", kind]
                    code, audit, audit_path = worker("dry_run", audit_args, limit + 60, cid)
                    item = {"course": cid, "audit_complete": audit.get("inventory_complete") is True,
                            "candidate_types": audit.get("candidate_types", {}), "audit_stop_reason": audit.get("stop_reason"),
                            "expected_exclusion_reasons": audit.get("expected_exclusion_reasons", {}),
                            "read_error_reasons": audit.get("read_error_reasons", {})}
                    report["courses"].append(item)
                    if code != 0 or not item["audit_complete"]:
                        if code not in {0, 3} or item["audit_complete"]:
                            raise ValueError("worker_audit_failed")
                        if audit.get("stop_reason") in {"api_access_or_rate_limit", "unexpected_oauth_account"}:
                            report["stop_reason"] = audit["stop_reason"]; break
                        continue
                    validate_inventory(audit, expected, [cid], now=utcnow(), task_types=plan["task_types"])
                    if not any(audit.get("candidate_types", {}).get(kind, 0) for kind in plan["task_types"]):
                        continue
                    # A long read-only audit can consume the UTC/runtime margin.
                    if time.monotonic() - started >= max_runtime or not can_start(day, 1200):
                        report["stop_reason"] = "runtime_or_utc_boundary"; break
                    args = ["--submit", "--course-id", str(cid), "--max-candidates", str(max_candidates),
                            "--max-submissions", str(max_candidates), "--max-runtime", str(remaining()),
                            "--audit-report", str(audit_path)]
                    for kind in plan["task_types"]:
                        args += ["--task-type", kind]
                    report["submission_count_complete"] = False
                    code, result, _ = worker("submit", args, remaining() + 60, cid)
                    report["submission_count_complete"] = True
                    report["submissions_sent"] += result.get("submissions_sent", 0)
                    item.update(accepted_after=result.get("accepted"), write_stop_reason=result.get("stop_reason"),
                                write_reasons=result.get("reasons", {}), write_elapsed_seconds=result.get("elapsed_seconds"))
                    reason = result.get("stop_reason", "")
                    if code not in {0, 2}:
                        raise ValueError("worker_submit_failed")
                    if code == 0 and count_today(load_state(state_path), day) < target:
                        raise ValueError("worker_submit_exit_inconsistent")
                    if reason in {"unresolved_submission", "api_access_or_rate_limit", "model_access_or_rate_limit"} or reason.startswith("groq_"):
                        report["stop_reason"] = reason; break
                if report["stop_reason"] == "inventory_exhausted" and count_today(load_state(state_path), day) >= target:
                    report["stop_reason"] = "target_reached"
                elif report["stop_reason"] == "inventory_exhausted" and any(not c["audit_complete"] for c in report["courses"]):
                    report["stop_reason"] = "incomplete_course_audits"
        except (Exception, KeyboardInterrupt) as exc:
            report["stop_reason"] = "interrupted" if isinstance(exc, KeyboardInterrupt) else safe_error(exc)
        finally:
            state = load_state(state_path)
            report["accepted"] = count_today(state, day)
            report["shortfall"] = max(0, target - report["accepted"])
            report["unresolved_count"] = sum(j.get("phase") == "sending" for j in state["jobs"].values())
            report["finished_at"] = utcnow().isoformat()
            report["elapsed_seconds"] = round(time.monotonic() - started, 3)
            if not report["submission_count_complete"]:
                report["submissions_sent_known"] = report["submissions_sent"]
                report["submissions_sent"] = None  # a crashed POST worker may have written; never claim zero
            own_api = api.metrics_snapshot() if hasattr(api, "metrics_snapshot") else {}
            report["timings"] = {
                "audit_wall_seconds": round(sum(w["elapsed_seconds"] for w in report["workers"] if w["mode"] == "dry_run"), 6),
                "model_seconds": round(sum(w.get("model_seconds", 0) for w in report["workers"]), 6),
                "stepik_http_seconds": round(own_api.get("http_seconds", 0) + sum(w.get("stepik_api", {}).get("http_seconds", 0) for w in report["workers"]), 6),
                "stepik_http_requests": own_api.get("http_requests", 0) + sum(w.get("stepik_api", {}).get("http_requests", 0) for w in report["workers"])}
            save_state(root / "reports/daily-latest.json", report)
            save_state(root / "reports" / ("daily-" + report["started_at"].replace(":", "-") + ".json"), report)
            print(json.dumps({k: report[k] for k in ("mode", "utc_day", "accepted", "target", "submissions_sent", "stop_reason", "shortfall", "unresolved_count")}), flush=True)
    if (report["accepted"] >= target and not report["unresolved_count"]
            and report["stop_reason"] in {"target_reached", "target_already_reached"}):
        return 0
    if report["stop_reason"] in {"inventory_exhausted", "daily_attempt_limit", "runtime_or_utc_boundary"}:
        return 2
    return 3  # systemd retries transient failures; pending writes remain GET-only.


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


if __name__ == "__main__":
    raise SystemExit(main())
