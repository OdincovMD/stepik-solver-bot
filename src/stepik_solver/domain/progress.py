from stepik_solver.domain.answers import SUPPORTED
from stepik_solver.domain.model_routing import routing_authorized


def count_today(state, day):
    return sum(x.get("date") == day and x.get("verified") is True for x in state["solved"].values())

def daily_authorized(state, account, model_digest, target, task_types):
    if routing_authorized(state, account, model_digest, target, task_types or SUPPORTED):
        return True
    marker = state.get("daily_authorization", {})
    return (marker.get("version") == 1 and marker.get("account") == account
            and marker.get("model_digest") == model_digest and marker.get("target") == target
            and marker.get("scope_policy") == "own_enrolled_courses"
            and marker.get("task_types") == sorted(task_types or SUPPORTED)
            and marker.get("authorization_source") == "daily_request_after_verified_target"
            and len(set(marker.get("proof_submissions", []))) >= target)

def full_score(result):
    from decimal import Decimal, InvalidOperation
    try:
        return result.get("status") == "correct" and Decimal(str(result.get("score"))) == 1
    except InvalidOperation:
        return False

def can_start(day, guard_seconds, now):
    remaining = 86400 - (now.hour * 3600 + now.minute * 60 + now.second)
    return now.date().isoformat() == day and remaining > guard_seconds
