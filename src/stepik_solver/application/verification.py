from stepik_solver.domain.progress import full_score
from stepik_solver.integrations.stepik import is_solved
from stepik_solver.shared.clock import parse_time, utcnow


def verify(api, state, day, expected):
    api.read_only = True
    if api.identity() != expected or state.get("account") != expected:
        raise ValueError("unexpected_oauth_account")
    checked = 0
    for sid, solved in state["solved"].items():
        if not solved.get("verified") or solved.get("date") != day:
            continue
        job = state["jobs"].get(sid, {})
        result = api.verdict(solved["submission_id"])
        if (job.get("type") != "choice" or result.get("id") != solved["submission_id"]
                or result.get("attempt") != job.get("attempt_id") or not full_score(result)
                or parse_time(result.get("time")).date().isoformat() != day
                or parse_time(result.get("time")) != parse_time(solved.get("server_time"))
                or parse_time(result.get("time")) > utcnow()):
            raise ValueError("daily_live_verdict_mismatch")
        api.existing_attempt(job["attempt_id"], int(sid))
        step = api.step(int(sid))
        if step.get("block", {}).get("name") != "choice" or is_solved(step, api) is not True:
            raise ValueError("daily_live_progress_mismatch")
        checked += 1
    if api.identity() != expected:
        raise ValueError("oauth_identity_changed")
    return checked
