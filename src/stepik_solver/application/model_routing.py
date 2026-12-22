"""Quota failover before Stepik submission; provider clients are injected."""

import time

from stepik_solver.domain.model_routing import (
    ORDER,
    ProviderQuotaError,
    cooldown_until,
    routing_identity,
)
from stepik_solver.shared.clock import utcnow


class PriorityModel:
    def __init__(self, models, identities, store, *, clock=utcnow, record=True):
        self.models, self.identities, self.store = models, identities, store
        self.clock, self.record = clock, record
        self.identity = routing_identity(identities)
        self.metrics = {}
        self.checked = set()

    def _select(self, excluded=()):
        for provider in ORDER:
            if provider in excluded or provider in self.store.cooling(self.clock()):
                continue
            if provider not in self.checked:
                try:
                    actual = self.models[provider].preflight()
                except ProviderQuotaError as exc:
                    self._limited(provider, exc)
                    continue
                if actual.get("digest") != self.identities[provider]["digest"]:
                    raise ValueError("routing_provider_binding_changed")
                self.checked.add(provider)
            if self.record:
                self.store.record("selected", self.clock(), provider)
            return provider
        if self.record:
            self.store.record("all_limited", self.clock())
        raise ValueError("routing_all_providers_limited")

    def _limited(self, provider, exc):
        if exc.provider != provider:
            raise ValueError("routing_quota_provider_mismatch")
        if self.record:
            self.store.record(
                "limited",
                self.clock(),
                provider,
                until=cooldown_until(exc, self.clock()),
            )

    def preflight(self):
        self._select()
        return dict(self.identity)

    def solve(self, step, attempt, feedback=None):
        if not self.record:
            raise ValueError("routing_read_only_mode")
        self.metrics = {}
        started = time.monotonic()
        excluded, calls = set(), []
        while len(excluded) < len(ORDER):
            provider = self._select(excluded)
            calls.append(provider)
            try:
                model = self.models[provider]
                answer = model.solve(
                    step,
                    attempt,
                    **({"feedback": feedback} if feedback is not None else {}),
                )
            except ProviderQuotaError as exc:
                self._limited(provider, exc)
                excluded.add(provider)
                continue
            finally:
                self.metrics = {
                    "provider": provider,
                    "model": self.identities[provider]["name"],
                    "provider_model_digest": self.identities[provider]["digest"],
                    "providers_attempted": list(calls),
                    "wall_seconds": round(time.monotonic() - started, 3),
                }
            self.metrics.update(
                {k: v for k, v in model.metrics.items() if k != "wall_seconds"}
            )
            return answer
        if self.record:
            self.store.record("all_limited", self.clock())
        raise ValueError("routing_all_providers_limited")
