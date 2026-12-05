"""Pure queries over the private solver journal; no network or writes."""
from datetime import datetime, timezone


def parse_time(value):
    if not isinstance(value, str):
        raise ValueError("missing_server_time")
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("ambiguous_server_time")
    return result.astimezone(timezone.utc)


def summarize(state, day, target):
    jobs = list(state["jobs"].values()) + [j for values in state.get("job_history", {}).values() for j in values]
    intents, submissions = set(), set()
    for job in jobs:
        sent = job.get("sent_at")
        if not sent or parse_time(sent).date().isoformat() != day:
            continue
        intents.add((job.get("attempt_id"), sent))
        if job.get("submission_id"):
            submissions.add(job["submission_id"])
    accepted = sum(x.get("date") == day and x.get("verified") is True for x in state["solved"].values())
    return {"utc_day": day, "accepted": accepted, "target": target, "shortfall": max(0, target - accepted),
            "post_intents": len(intents), "confirmed_submissions": len(submissions),
            "submission_count_exact": len(intents) == len(submissions),
            "unresolved_count": sum(j.get("phase") == "sending" for j in state["jobs"].values())}
