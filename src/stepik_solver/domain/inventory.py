from datetime import datetime, timezone

from stepik_solver.domain.answers import SUPPORTED
from stepik_solver.shared.clock import parse_time

VERSION = 1

def audit_scope(course_ids=None):
    ids = sorted(set(course_ids or []))
    if any(type(cid) is not int or cid <= 0 for cid in ids):
        raise ValueError("invalid_audit_course_ids")
    return {"kind": "courses" if ids else "all", "course_ids": ids}

def validate_inventory(report, account, course_ids=None, now=None, step_id=None, task_types=None):
    if (report.get("account") != account or not report.get("inventory_complete")
        or report.get("audit_version") != VERSION or report.get("read_errors")
        or report.get("stop_reason") != "inventory_exhausted"):
        raise ValueError("complete_read_only_account_audit_required")
    requested = audit_scope(course_ids)
    covered = report.get("audit_scope", {"kind": "all", "course_ids": []})
    if requested["kind"] == "courses" and not set(requested["course_ids"]) <= {c["id"] for c in report.get("course_list", [])}:
        raise ValueError("requested_course_not_in_completed_audit")
    if covered["kind"] == "courses" and requested != covered:
        raise ValueError("completed_audit_does_not_cover_requested_courses")
    if covered["kind"] not in {"all", "courses"}:
        raise ValueError("unknown_audit_scope")
    if requested["kind"] == "all" and not report.get("account_inventory_complete", covered["kind"] == "all"):
        raise ValueError("complete_account_audit_required_for_unscoped_writes")
    if not set(task_types or SUPPORTED) <= set(report.get("audited_task_types", SUPPORTED)):
        raise ValueError("completed_audit_does_not_cover_task_types")
    age = ((now or datetime.now(timezone.utc)) - parse_time(report.get("finished_at"))).total_seconds()
    if not 0 <= age <= 86400:
        raise ValueError("recent_read_only_account_audit_required")
    if step_id is not None and not any(x.get("step") == step_id and x.get("reason") == "candidate_dataset_not_checked" for x in report.get("items", [])):
        raise ValueError("selected_step_not_in_completed_audit")
