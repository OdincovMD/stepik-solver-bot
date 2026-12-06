"""Remote-provider contracts with synthetic tasks and credentials; no network."""
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from requests.structures import CaseInsensitiveDict

from stepik_solver.application.credentials import activate, install_key
from stepik_solver.application.solving import run
from stepik_solver.infrastructure.journal import load_state
from stepik_solver.integrations.llm.factory import configured_model
from stepik_solver.integrations.llm.groq import BASE, MODEL, GroqModel
from tests.support.fixtures import NOW, FakeApi


class Response:
    def __init__(self, data, status=200, headers=None):
        self.data, self.status_code = data, status
        self.headers = CaseInsensitiveDict(headers or {})
        self.closed = False
    def json(self):
        return self.data
    def close(self):
        self.closed = True


def completion(answer=None, finish="stop"):
    return Response({"choices": [{"finish_reason": finish, "message": {
        "content": json.dumps(answer or {"skip": False, "choices": [True, False]}),
        "reasoning": "PRIVATE_REASONING"}}], "usage": {"prompt_tokens": 80, "completion_tokens": 30}})


class Transport:
    def __init__(self, replies):
        self.replies, self.calls = iter(replies), []
    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        if not url.startswith(BASE + "/") or kwargs.get("allow_redirects") is not False:
            raise AssertionError("unsafe transport")
        return next(self.replies)


def models():
    return Response({"data": [{"id": MODEL, "created": 123, "context_window": 131072}]})


class GroqTests(unittest.TestCase):
    def test_explicit_loopback_socks_proxy_is_supported(self):
        model = GroqModel(proxy_url="socks5h://127.0.0.1:11808")
        self.assertEqual(model.proxies, {"https": "socks5h://127.0.0.1:11808"})

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.key = self.root / "groq.key"
        self.key.write_text("gsk_" + "OFFLINE_" * 6)
        self.key.chmod(0o600)
        self.step = {"id": 1, "block": {"name": "choice", "text": "Synthetic question"}}
        self.attempt = {"dataset": {"options": ["A", "B"], "is_multiple_choice": False}}

    def model(self, responses, **kwargs):
        self.transport = Transport(responses)
        return GroqModel(key_file=self.key, session=self.transport, **kwargs)

    def test_valid_json_uses_explicit_provider_proxy_and_no_reasoning_logs(self):
        model = self.model([models(), completion()], proxy_url="http://127.0.0.1:10809")
        identity = model.preflight()
        self.assertEqual(identity["provider"], "groq")
        self.assertEqual(model.solve(self.step, self.attempt), {"choices": [True, False]})
        call = self.transport.calls[-1][2]
        self.assertFalse(model.session.trust_env)
        self.assertEqual(call["proxies"], {"https": "http://127.0.0.1:10809"})
        self.assertFalse(call["json"]["stream"])
        self.assertFalse(call["json"]["include_reasoning"])
        self.assertTrue(call["json"]["response_format"]["json_schema"]["strict"])
        self.assertNotIn("PRIVATE_REASONING", json.dumps(model.metrics))
        self.assertNotIn(self.key.read_text(), json.dumps(identity))

    def test_unauthorized_preflight_creates_no_stepik_attempt(self):
        api = FakeApi()
        model = self.model([Response({}, 401)])
        with patch("stepik_solver.application.solving.utcnow", return_value=NOW), patch("sys.stdout", new_callable=io.StringIO):
            with self.assertRaisesRegex(ValueError, "groq_http_401"):
                run(api, model, self.root / "progress.json", dry_run=False,
                    expected_user=42, canary=True, check_model=True)
        self.assertEqual(api.created, [])
        self.assertEqual(api.sent, [])
        self.assertEqual(len(self.transport.calls), 1)

    def test_retry_after_is_honoured_and_bounded(self):
        model = self.model([Response({}, 429, {"Retry-After": "2.5"}), completion()])
        with patch("stepik_solver.integrations.llm.groq.time.sleep") as sleep:
            model.solve(self.step, self.attempt)
        sleep.assert_called_once_with(2.5)
        self.assertEqual(model.metrics["busy_retries"], 1)
        model = self.model([Response({}, 429, {"Retry-After": "300"})])
        with patch("stepik_solver.integrations.llm.groq.time.sleep") as sleep, self.assertRaisesRegex(ValueError, "rate_limit_budget"):
            model.solve(self.step, self.attempt)
        sleep.assert_not_called()

    def test_invalid_shape_skip_and_truncation_never_become_answers(self):
        for response, reason in ((completion({"skip": False, "choices": [True]}), "invalid_choices"),
                                 (completion({"skip": True, "choices": []}), "model_abstained"),
                                 (completion(finish="length"), "truncated_or_incomplete")):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                self.model([response]).solve(self.step, self.attempt)

    def test_key_permissions_and_exfiltration_endpoints_are_rejected(self):
        self.key.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "key_file_must_be_private"):
            self.model([]).headers()
        with self.assertRaisesRegex(ValueError, "supported_groq_endpoint"):
            GroqModel(base_url="https://example.invalid/v1")
        with self.assertRaisesRegex(ValueError, "explicit_loopback"):
            GroqModel(proxy_url="http://other-host:8080")

    def test_explicit_provider_does_not_fall_back_to_local_model(self):
        with patch.dict(os.environ, {"LLM_PROVIDER": "groq", "LLM_MODEL": MODEL,
             "LLM_BASE_URL": BASE, "LLM_MAX_TOKENS": "2048", "LLM_API_KEY_FILE": str(self.key)}):
            self.assertIsInstance(configured_model(), GroqModel)

    def test_model_metadata_binding_is_stable_across_rate_headers(self):
        first, second = models(), models()
        first.headers["x-ratelimit-remaining-tokens"] = "300"
        second.headers["x-ratelimit-remaining-tokens"] = "200"
        model = self.model([first, second])
        self.assertEqual(model.preflight()["digest"], model.preflight()["digest"])

    def test_provider_failure_during_generation_stops_other_tasks(self):
        api = FakeApi(["correct"] * 3)
        model = self.model([models(), Response({}, 401)])
        with patch("stepik_solver.application.solving.utcnow", return_value=NOW), patch("sys.stdout", new_callable=io.StringIO):
            run(api, model, self.root / "progress.json", dry_run=False,
                expected_user=42, check_model=True)
        self.assertEqual(api.created, [1])
        self.assertEqual(api.sent, [])
        report = json.loads((self.root / "reports/latest.json").read_text())
        self.assertEqual(report["stop_reason"], "model_access_or_rate_limit")

    def test_daily_target_counts_25_unique_steps_and_stops_on_restart(self):
        from tests.support.fixtures import FakeSolver
        api = FakeApi(["correct"] * 30)
        with patch("stepik_solver.application.solving.utcnow", return_value=NOW), patch("sys.stdout", new_callable=io.StringIO):
            self.assertEqual(run(api, FakeSolver(), self.root / "progress.json", dry_run=False, expected_user=42), 25)
            self.assertEqual(run(api, FakeSolver(), self.root / "progress.json", dry_run=False, expected_user=42), 25)
        self.assertEqual(len(api.sent), 25)
        self.assertEqual(len(load_state(self.root / "progress.json")["solved"]), 25)

    def test_type_filter_does_not_create_unsupported_profile_attempts(self):
        from tests.support.fixtures import FakeSolver
        api = FakeApi(["correct", "correct"])
        api.tasks[0]["block"]["name"] = "matching"
        with patch("stepik_solver.application.solving.utcnow", return_value=NOW), patch("sys.stdout", new_callable=io.StringIO):
            run(api, FakeSolver(), self.root / "progress.json", dry_run=False, expected_user=42,
                canary=True, task_types={"choice"})
        self.assertEqual(api.created, [2])
        self.assertEqual(len(api.sent), 1)

    def test_activation_preserves_oauth_and_refuses_bad_replacement(self):
        env = self.root / "stepik_solver.integrations.stepik.env"
        original = "STEPIK_CLIENT_ID=offline\nSTEPIK_CLIENT_SECRET=OFFLINE_SECRET\nDAILY_TARGET=26\n"
        env.write_text(original); env.chmod(0o600)
        old_key = self.key.read_text()
        with patch("stepik_solver.application.credentials.GroqModel") as factory, patch.dict(os.environ, {}, clear=True):
            factory.return_value.preflight.side_effect = ValueError("groq_http_401")
            with self.assertRaisesRegex(ValueError, "401"):
                install_key(env, self.key, "gsk_" + "NEW_OFFLINE_" * 4, None)
        self.assertEqual(self.key.read_text(), old_key)
        self.assertEqual(env.read_text(), original)
        with patch("stepik_solver.application.credentials.GroqModel") as factory, patch.dict(os.environ, {}, clear=True):
            factory.return_value.preflight.return_value = {"provider": "groq", "name": MODEL}
            activate(env, self.key, "http://127.0.0.1:10809")
        self.assertIn("STEPIK_CLIENT_SECRET=OFFLINE_SECRET\n", env.read_text())
        self.assertIn("DAILY_TARGET=26\n", env.read_text())
        self.assertEqual(env.stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
