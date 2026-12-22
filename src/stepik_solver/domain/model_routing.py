"""Priority routing rules, safe labels and explicit quota signals. No I/O."""

import math
from datetime import datetime, timedelta, timezone

from stepik_solver.shared.serialization import digest

ORDER = ("cloudflare", "groq")
MODELS = {"cloudflare": "@cf/openai/gpt-oss-120b", "groq": "openai/gpt-oss-120b"}
LABELS = {
    "cloudflare": "Cloudflare · @cf/openai/gpt-oss-120b",
    "groq": "Groq · openai/gpt-oss-120b",
}


class ProviderQuotaError(ValueError):
    """Only a definite rejection by the provider may trigger failover."""

    def __init__(self, provider, code, *, retry_after=60, daily=False):
        super().__init__(code)
        self.provider, self.daily = provider, daily
        try:
            delay = float(retry_after)
            if not math.isfinite(delay):
                raise ValueError()
        except (ValueError, TypeError):
            delay = 60
        self.retry_after = max(1, min(delay, 7 * 86400))


def cooldown_until(exc, now):
    if exc.daily:
        return datetime.combine(
            now.date() + timedelta(days=1), datetime.min.time(), timezone.utc
        )
    return now + timedelta(seconds=exc.retry_after)


def routing_identity(identities):
    if tuple(identities) != ORDER or any(
        identities[p].get("provider") != p
        or identities[p].get("name") != MODELS[p]
        or not identities[p].get("digest")
        for p in ORDER
    ):
        raise ValueError("routing_provider_identity_invalid")
    identity = {
        "provider": "priority",
        "name": "cloudflare_then_groq",
        "policy_version": 1,
        "providers": [
            {"provider": p, "name": MODELS[p], "digest": identities[p]["digest"]}
            for p in ORDER
        ],
    }
    identity["digest"] = digest(identity)
    return identity


def routing_authorized(state, account, binding, target, task_types):
    marker = state.get("routing_authorization", {})
    identity = marker.get("identity", {})
    proofs = marker.get("provider_proofs", {})
    try:
        rows = identity["providers"]
        unhashed = {k: v for k, v in identity.items() if k != "digest"}
        return (
            marker.get("version") == 1
            and marker.get("account") == account
            and marker.get("target") == target
            and target > 0
            and marker.get("model_digest")
            == binding
            == identity.get("digest")
            == digest(unhashed)
            and identity.get("provider") == "priority"
            and identity.get("policy_version") == 1
            and tuple(r["provider"] for r in rows) == ORDER
            and marker.get("task_types") == sorted(task_types)
            and marker.get("scope_policy") == "own_enrolled_courses"
            and marker.get("authorization_source")
            == "routing_request_after_verified_provider_days"
            and all(
                r["name"] == MODELS[r["provider"]]
                and proofs[r["provider"]]["model_digest"] == r["digest"]
                and len(set(proofs[r["provider"]]["submission_ids"])) >= target
                and bool(proofs[r["provider"]]["utc_day"])
                for r in rows
            )
        )
    except (KeyError, TypeError, ValueError):
        return False
