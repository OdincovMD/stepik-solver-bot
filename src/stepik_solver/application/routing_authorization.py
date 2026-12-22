"""Authorize a policy only from each provider's own live verified target day."""

from collections import defaultdict

from stepik_solver.domain.model_routing import ORDER, routing_identity
from stepik_solver.domain.progress import full_score
from stepik_solver.integrations.stepik import is_solved
from stepik_solver.shared.clock import parse_time, utcnow


def authorize_routing(
    api, state, identities, expected, target, task_types, previous_plan
):
    api.read_only = True
    if api.identity() != expected or state.get("account") != expected:
        raise ValueError("unexpected_oauth_account")
    if (
        target <= 0
        or previous_plan.get("account") != expected
        or previous_plan.get("target") != target
        or previous_plan.get("task_types") != sorted(task_types)
    ):
        raise ValueError("routing_existing_daily_profile_required")
    if any(job.get("phase") == "sending" for job in state["jobs"].values()):
        raise ValueError("unresolved_submission")
    identity = routing_identity(identities)
    proofs = {}
    for provider in ORDER:
        binding = identities[provider]["digest"]
        days = defaultdict(list)
        for sid, solved in state["solved"].items():
            job = state["jobs"].get(sid, {})
            native = job.get("provider_model_digest", job.get("model_digest"))
            if (
                solved.get("verified") is True
                and job.get("reason") == "accepted"
                and native == binding
                and job.get("type") in task_types
                and solved.get("submission_id") == job.get("submission_id")
            ):
                days[solved["date"]].append((sid, solved, job))
        eligible = sorted(
            day
            for day, rows in days.items()
            if len({s["submission_id"] for _, s, _ in rows}) >= target
        )
        if not eligible:
            raise ValueError("routing_verified_native_target_day_required")
        day = eligible[-1]
        rows = days[day][:target]
        if {j["type"] for _, _, j in rows} != set(task_types):
            raise ValueError("routing_task_profile_not_demonstrated")
        ids = []
        for sid, solved, job in rows:
            result = api.verdict(solved["submission_id"])
            if (
                result.get("id") != solved["submission_id"]
                or result.get("attempt") != job.get("attempt_id")
                or not full_score(result)
                or parse_time(result.get("time")).date().isoformat() != day
                or parse_time(result.get("time"))
                != parse_time(solved.get("server_time"))
                or parse_time(result.get("time")) > utcnow()
            ):
                raise ValueError("routing_proof_verdict_changed")
            api.existing_attempt(
                job["attempt_id"], int(sid)
            )  # checks user and step on the live API
            step = api.step(int(sid))
            if (
                step.get("block", {}).get("name") != job["type"]
                or is_solved(step, api) is not True
            ):
                raise ValueError("routing_proof_progress_changed")
            ids.append(result["id"])
        proofs[provider] = {
            "model_digest": binding,
            "utc_day": day,
            "submission_ids": sorted(set(ids)),
        }
    if api.identity() != expected:
        raise ValueError("oauth_identity_changed_during_routing_authorization")
    marker = {
        "version": 1,
        "account": expected,
        "model_digest": identity["digest"],
        "identity": identity,
        "target": target,
        "task_types": sorted(task_types),
        "scope_policy": "own_enrolled_courses",
        "provider_proofs": proofs,
        "authorized_at": utcnow().isoformat(),
        "authorization_source": "routing_request_after_verified_provider_days",
    }
    plan = {k: v for k, v in previous_plan.items() if k != "proof_submissions"}
    plan.update(
        {
            k: marker[k]
            for k in ("model_digest", "authorization_source", "authorized_at")
        }
    )
    return marker, plan
