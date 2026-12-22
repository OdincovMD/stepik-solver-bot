"""Explicit remote Groq client. Credentials and response contents are never logged."""
import hashlib
import json
import math
import re
import stat
import time
from pathlib import Path

import requests

from stepik_solver.domain.model_routing import ProviderQuotaError
from stepik_solver.integrations.llm.chat import PROMPT_VERSION, chat_reply, chat_request

BASE = "https://api.groq.com/openai/v1"
MODEL = "openai/gpt-oss-120b"
VERSION = PROMPT_VERSION
RATE_HEADERS = ("retry-after", "x-ratelimit-limit-requests", "x-ratelimit-limit-tokens",
                "x-ratelimit-remaining-requests", "x-ratelimit-remaining-tokens",
                "x-ratelimit-reset-requests", "x-ratelimit-reset-tokens")


class GroqModel:
    def __init__(self, model=MODEL, *, key_file=None, base_url=BASE, session=None,
                 max_tokens=4096, timeout=180, busy_seconds=120, proxy_url=None):
        if model != MODEL or base_url.rstrip("/") != BASE:
            raise ValueError("explicit_supported_groq_endpoint_required")
        if not 128 <= max_tokens <= 8192:
            raise ValueError("invalid_groq_output_limit")
        if proxy_url and not re.fullmatch(r"(?:http|socks5h)://127\.0\.0\.1:[0-9]{1,5}", proxy_url):
            raise ValueError("groq_proxy_must_be_explicit_loopback")
        self.model, self.base = model, BASE
        self.key_file = Path(key_file or Path.home() / ".config/stepik-daily-bot/groq.key")
        self.session = session or requests.Session()
        self.session.trust_env = False
        self.max_tokens, self.timeout, self.busy_seconds = max_tokens, timeout, busy_seconds
        self.proxies = {"https": proxy_url} if proxy_url else {}
        self.metrics = {}

    def headers(self):
        try:
            if self.key_file.is_symlink() or stat.S_IMODE(self.key_file.stat().st_mode) & 0o077:
                raise ValueError("groq_key_file_must_be_private")
            key = self.key_file.read_text().strip()
            if not re.fullmatch(r"gsk_[A-Za-z0-9_-]{20,}", key):
                raise ValueError("invalid_groq_key_file")
            return {"Authorization": "Bearer " + key, "User-Agent": "stepik-solver-bot/1.0"}
        except OSError:
            raise ValueError("private_groq_key_required") from None

    def request(self, method, path, **kwargs):
        waiting = retries = 0
        while True:
            try:
                response = self.session.request(method, self.base + path, headers=self.headers(),
                    proxies=self.proxies, timeout=(10, self.timeout), allow_redirects=False, **kwargs)
            except requests.RequestException:
                raise ValueError("groq_transport_failed") from None
            if response.status_code != 429:
                break
            try:
                delay = float(response.headers.get("retry-after", "10"))
                if not math.isfinite(delay):
                    raise ValueError()
                delay = max(1, delay)
            except ValueError:
                delay = 10
            response.close()
            if waiting + delay > self.busy_seconds:
                raise ProviderQuotaError("groq", "groq_rate_limit_budget_exhausted", retry_after=delay)
            # Keep individual waits bounded without ignoring the provider's delay.
            remaining = delay
            while remaining:
                pause = min(30, remaining)
                time.sleep(pause)
                remaining -= pause
            waiting += delay
            retries += 1
        try:
            limits = {key: response.headers[key] for key in RATE_HEADERS if key in response.headers}
            if response.status_code != 200:
                raise ValueError("groq_http_" + str(response.status_code))
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError("groq_invalid_response")
            return data, limits, waiting, retries
        except (requests.RequestException, json.JSONDecodeError):
            raise ValueError("groq_invalid_response") from None
        finally:
            response.close()

    def preflight(self):
        data, limits, _, _ = self.request("GET", "/models")
        entries = data.get("data")
        if not isinstance(entries, list) or any(not isinstance(x, dict) for x in entries):
            raise ValueError("groq_invalid_response")
        entry = next((x for x in entries if x.get("id") == self.model), None)
        if entry is None:
            raise ValueError("groq_model_not_available")
        identity = {"provider": "groq", "endpoint": self.base, "name": self.model,
                    "created": entry.get("created"), "context": entry.get("context_window"),
                    "max_tokens": self.max_tokens, "reasoning_effort": "medium", "prompt_version": VERSION}
        identity["digest"] = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        identity["rate_limits"] = limits
        identity["weights_identity"] = "provider_model_metadata_only"
        return identity

    def solve(self, step, attempt, feedback=None):
        self.metrics = {}
        payload = chat_request(self.model, step, attempt, self.max_tokens, feedback=feedback)
        started = time.monotonic()
        result, limits, waiting, retries = self.request("POST", "/chat/completions", json=payload)
        try:
            usage = result.get("usage") or {}
            self.metrics = {"provider": "groq", "wall_seconds": round(time.monotonic() - started, 3),
                            "busy_wait_seconds": waiting, "busy_retries": retries,
                            "usage": {k: usage[k] for k in ("prompt_tokens", "completion_tokens", "total_tokens",
                                      "completion_tokens_details") if k in usage}, "rate_limits": limits}
            return chat_reply(result, step, attempt, provider="groq")
        except (KeyError, TypeError, json.JSONDecodeError):
            raise ValueError("groq_invalid_response") from None
