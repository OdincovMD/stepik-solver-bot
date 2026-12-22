"""Synthetic provider quotas, restart safety, native proofs and notification delivery."""

import copy
import io
import json
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from stepik_solver.application.model_routing import PriorityModel
from stepik_solver.application.routing_authorization import authorize_routing
from stepik_solver.application.solving import run
from stepik_solver.domain.model_routing import (
    MODELS,
    ORDER,
    ProviderQuotaError,
    cooldown_until,
    routing_authorized,
    routing_identity,
)
from stepik_solver.infrastructure.journal import load_state, save_state
from stepik_solver.infrastructure.model_routing import RoutingStore, read_routing
from stepik_solver.integrations.llm.cloudflare import CloudflareModel
from stepik_solver.integrations.llm.factory import configured_model
from stepik_solver.integrations.llm.groq import GroqModel
from stepik_solver.notifications.delivery import dispatch
from stepik_solver.notifications.domain import Event, notification
from stepik_solver.notifications.source import read_day, read_model_events
from tests.support.fixtures import DAY, NOW, FakeSolver, ProofApi
from tests.unit.test_cloudflare import Transport as CloudflareTransport
from tests.unit.test_cloudflare import catalog
from tests.unit.test_groq import Response, completion, models
from tests.unit.test_groq import Transport as GroqTransport


class Model:
    def __init__(self, provider, outcomes=()):
        self.identity = {
            "provider": provider,
            "name": MODELS[provider],
            "digest": provider + "-native",
        }
        self.outcomes = iter(outcomes)
        self.calls, self.gets = 0, 0
        self.metrics = {"provider": provider, "usage": {"total_tokens": 10}}

    def preflight(self):
        self.gets += 1
        return dict(self.identity)

    def solve(self, step, attempt, **kwargs):
        self.calls += 1
        value = next(self.outcomes, {"choices": [True, False]})
        if isinstance(value, Exception):
            raise value
        return value


class RoutingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.now = NOW
        self.models = {p: Model(p) for p in ORDER}
        self.identities = {p: dict(m.identity) for p, m in self.models.items()}
        self.binding = routing_identity(self.identities)["digest"]
        self.store = RoutingStore(self.root, 42, self.binding)
        self.router = self.make_router()

    def make_router(self):
        return PriorityModel(
            self.models, self.identities, self.store, clock=lambda: self.now
        )

    def quota(self, p, **kwargs):
        return ProviderQuotaError(p, p + "_quota", **kwargs)

    def solve(self):
        return self.router.solve({}, {})

    def test_primary_success_never_uses_backup(self):
        identity = self.router.preflight()
        self.assertEqual(self.solve(), {"choices": [True, False]})
        self.assertEqual(identity["digest"], self.binding)
        self.assertEqual(self.models["groq"].gets, 0)
        self.assertEqual(
            self.router.metrics["provider_model_digest"], "cloudflare-native"
        )
        self.assertEqual(self.store.path.stat().st_mode & 0o777, 0o600)

    def test_quota_falls_back_once_and_preserves_cooldown_across_restart(self):
        self.models["cloudflare"].outcomes = iter(
            [self.quota("cloudflare", daily=True)]
        )
        self.solve()
        self.assertEqual(self.router.metrics["provider"], "groq")
        self.assertEqual(
            self.router.metrics["providers_attempted"], ["cloudflare", "groq"]
        )
        self.router = self.make_router()
        self.solve()
        self.assertEqual(self.models["cloudflare"].calls, 1)
        self.assertEqual(self.models["groq"].calls, 2)
        self.assertEqual(self.router.preflight()["digest"], self.binding)

    def test_primary_is_reconsidered_after_utc_reset(self):
        self.models["cloudflare"].outcomes = iter(
            [self.quota("cloudflare", daily=True)]
        )
        self.solve()
        self.now += timedelta(days=1)
        self.router = self.make_router()
        self.solve()
        self.assertEqual(self.router.metrics["provider"], "cloudflare")

    def test_retry_after_is_honored_without_sleep(self):
        self.models["cloudflare"].outcomes = iter(
            [self.quota("cloudflare", retry_after=300)]
        )
        self.solve()
        self.now += timedelta(seconds=299)
        self.solve()
        self.assertEqual(self.models["cloudflare"].calls, 1)
        self.now += timedelta(seconds=1)
        self.solve()
        self.assertEqual(self.models["cloudflare"].calls, 2)

    def test_both_limited_stop_then_restart_does_not_spend_quota(self):
        for p in ORDER:
            self.models[p].outcomes = iter([self.quota(p, retry_after=600)])
        with self.assertRaisesRegex(ValueError, "routing_all_providers_limited"):
            self.solve()
        self.router = self.make_router()
        with self.assertRaisesRegex(ValueError, "routing_all_providers_limited"):
            self.router.preflight()
        self.assertEqual([self.models[p].calls for p in ORDER], [1, 1])
        self.assertEqual(
            sum(e["kind"] == "all_limited" for e in self.store.read()["events"]), 1
        )

    def test_auth_timeout_invalid_answer_abstention_do_not_fall_back(self):
        for code in [
            "cloudflare_http_401",
            "cloudflare_http_403",
            "cloudflare_http_500",
            "cloudflare_transport_failed",
            "cloudflare_invalid_response",
            "model_abstained",
            "invalid_choices",
            "cloudflare_output_truncated",
        ]:
            with self.subTest(code=code):
                self.models["cloudflare"].outcomes = iter([ValueError(code)])
                with self.assertRaisesRegex(ValueError, "^" + code + "$"):
                    self.solve()
        self.assertEqual(self.models["groq"].calls, 0)
        self.assertEqual(self.store.read()["cooldowns"], {})

    def test_backup_binding_is_checked_before_generation(self):
        self.models["cloudflare"].outcomes = iter([self.quota("cloudflare")])
        self.models["groq"].identity["digest"] = "changed"
        with self.assertRaisesRegex(ValueError, "routing_provider_binding_changed"):
            self.solve()
        self.assertEqual(self.models["groq"].calls, 0)

    def test_store_rejects_changed_account_or_binding(self):
        self.router.preflight()
        for account, binding in [(99, self.binding), (42, "different")]:
            with self.assertRaisesRegex(ValueError, "routing_state_binding_mismatch"):
                RoutingStore(self.root, account, binding).read()

    def test_doctor_preflight_does_not_write_state(self):
        PriorityModel(
            self.models, self.identities, self.store, record=False
        ).preflight()
        self.assertFalse(self.store.path.exists())
        self.assertEqual([m.calls for m in self.models.values()], [0, 0])

    def test_quota_delay_sanitization(self):
        for value in ["nan", "inf", "SECRET", None]:
            exc = self.quota("groq", retry_after=value)
            self.assertEqual(cooldown_until(exc, NOW), NOW + timedelta(seconds=60))

    def test_native_groq_429_is_a_typed_signal_without_internal_retry(self):
        key = self.root / "groq.key"
        key.write_text("gsk_" + "OFFLINE_" * 6)
        key.chmod(0o600)
        transport = GroqTransport([Response({}, 429, {"retry-after": "1800"})])
        model = GroqModel(key_file=key, busy_seconds=0, session=transport)
        with self.assertRaises(ProviderQuotaError) as raised:
            model.request("POST", "/chat/completions")
        self.assertEqual(raised.exception.retry_after, 1800)
        self.assertEqual(len(transport.calls), 1)

    def test_preflight_quota_selects_backup_without_generation(self):
        with patch.object(
            self.models["cloudflare"],
            "preflight",
            side_effect=self.quota("cloudflare", daily=True),
        ):
            self.router.preflight()
        self.assertEqual(self.store.read()["active"], "groq")
        self.assertEqual([self.models[p].calls for p in ORDER], [0, 0])

    def test_cooling_worker_sends_no_second_candidate_and_keeps_attempt_budget(self):
        api = ProofApi(["correct"] * 3)
        for p in ORDER:
            self.models[p].outcomes = iter([self.quota(p, retry_after=600)])
        with (
            patch("stepik_solver.application.solving.utcnow", return_value=NOW),
            patch("sys.stdout", new_callable=io.StringIO),
        ):
            run(
                api,
                self.router,
                self.root / "progress.json",
                target=2,
                dry_run=False,
                expected_user=42,
                check_model=True,
                max_candidates=100,
            )
        state = load_state(self.root / "progress.json")
        self.assertEqual(api.created, [1])
        self.assertEqual(api.sent, [])
        self.assertEqual(len(state["attempted"]), 1)
        self.assertFalse(any(j["phase"] == "sending" for j in state["jobs"].values()))

    def test_cli_activation_is_backed_up_and_preserves_native_markers(self):
        from stepik_solver.cli.routing import main

        api, path = self.prepare_proofs()
        api.read_only = False
        config = self.root / "config"
        config.mkdir(mode=0o700)
        env, plan = config / "stepik.env", config / "daily-plan.json"
        env.write_text(
            "STEPIK_CLIENT_ID=synthetic\nSTEPIK_CLIENT_SECRET=synthetic\n"
            "STEPIK_EXPECTED_USER_ID=42\nDAILY_TARGET=2\nLLM_PROVIDER=groq\nSTATE_DIR="
            + str(self.root)
            + "\n"
        )
        env.chmod(0o600)
        save_state(plan, self.plan)
        state = load_state(path)
        state["canary"], state["trial"], state["daily_authorization"] = (
            {"original": 1},
            {"original": 2},
            {"original": 3},
        )
        save_state(path, state)
        args = [
            "routing",
            "--activate",
            "--env-file",
            str(env),
            "--routing-file",
            str(config / "routing.json"),
        ]
        with (
            patch("sys.argv", args),
            patch("sys.stdout", new_callable=io.StringIO),
            patch(
                "stepik_solver.cli.routing.CloudflareModel",
                return_value=self.models["cloudflare"],
            ),
            patch(
                "stepik_solver.cli.routing.GroqModel", return_value=self.models["groq"]
            ),
            patch("stepik_solver.cli.routing.Stepik", return_value=api),
        ):
            before_posts = len(api.sent)
            self.assertEqual(main(), 0)
        self.assertEqual(len(api.sent), before_posts)
        self.assertIn("LLM_PROVIDER=priority", env.read_text())
        current = load_state(path)
        self.assertEqual(
            {k: v for k, v in current.items() if k != "routing_authorization"}, state
        )
        self.assertEqual(json.loads(plan.read_text())["model_digest"], self.binding)
        self.assertEqual((config / "routing.json").stat().st_mode & 0o777, 0o600)
        self.assertEqual(len(list((self.root / "maintenance").glob("routing-*"))), 1)

    def test_cli_failed_plan_write_rolls_back_configuration_and_journal(self):
        from stepik_solver.cli.routing import main
        from stepik_solver.infrastructure.config import private_text

        api, path = self.prepare_proofs()
        env = self.root / "stepik.env"
        env.write_text(
            "STEPIK_CLIENT_ID=synthetic\nSTEPIK_CLIENT_SECRET=synthetic\n"
            "STEPIK_EXPECTED_USER_ID=42\nDAILY_TARGET=2\nSTATE_DIR="
            + str(self.root)
            + "\n"
        )
        env.chmod(0o600)
        plan = self.root / "daily-plan.json"
        save_state(plan, self.plan)
        original = {p: p.read_bytes() for p in [env, plan, path]}
        failed = False

        def write(p, text, **kw):
            nonlocal failed
            if p == plan and not failed:
                failed = True
                raise OSError("PRIVATE")
            return private_text(p, text, **kw)

        with (
            patch(
                "sys.argv",
                [
                    "routing",
                    "--activate",
                    "--env-file",
                    str(env),
                    "--routing-file",
                    str(self.root / "routing.json"),
                ],
            ),
            patch("sys.stdout", new_callable=io.StringIO) as stdout,
            patch(
                "stepik_solver.cli.routing.CloudflareModel",
                return_value=self.models["cloudflare"],
            ),
            patch(
                "stepik_solver.cli.routing.GroqModel", return_value=self.models["groq"]
            ),
            patch("stepik_solver.cli.routing.Stepik", return_value=api),
            patch("stepik_solver.cli.routing.private_text", side_effect=write),
        ):
            self.assertEqual(main(), 1)
            self.assertNotIn("PRIVATE", stdout.getvalue())
        self.assertEqual({p: p.read_bytes() for p in original}, original)
        self.assertFalse((self.root / "routing.json").exists())

    def prepare_proofs(self):
        api = ProofApi(["correct"] * 8)
        path = self.root / "progress.json"
        with (
            patch("stepik_solver.application.solving.utcnow", return_value=NOW),
            patch("sys.stdout", new_callable=io.StringIO),
        ):
            run(
                api,
                FakeSolver(),
                path,
                target=2,
                dry_run=False,
                expected_user=42,
                model_digest="cloudflare-native",
                task_types={"choice"},
            )
            run(
                api,
                FakeSolver(),
                path,
                target=4,
                dry_run=False,
                expected_user=42,
                model_digest="groq-native",
                task_types={"choice"},
            )
        self.plan = {
            "version": 1,
            "account": 42,
            "target": 2,
            "task_types": ["choice"],
            "scope_policy": "own_enrolled_courses",
            "preferred_courses": [5],
        }
        return api, path

    def authorize(self, api, state):
        return authorize_routing(
            api, state, self.identities, 42, 2, {"choice"}, self.plan
        )

    def test_authorization_uses_independent_live_proofs_preserves_native_markers(self):
        api, path = self.prepare_proofs()
        state = load_state(path)
        state.update(
            canary={"original": True},
            trial={"original": True},
            daily_authorization={"original": True},
        )
        before = copy.deepcopy(state)
        marker, plan = self.authorize(api, state)
        self.assertEqual(state, before)
        state["routing_authorization"] = marker
        self.assertTrue(routing_authorized(state, 42, self.binding, 2, {"choice"}))
        self.assertEqual(plan["model_digest"], self.binding)
        for p in ORDER:
            self.assertEqual(
                marker["provider_proofs"][p]["model_digest"], p + "-native"
            )
        self.assertFalse(routing_authorized(state, 99, self.binding, 2, {"choice"}))
        self.assertFalse(routing_authorized(state, 42, self.binding, 3, {"choice"}))
        self.assertFalse(routing_authorized(state, 42, self.binding, 2, {"matching"}))
        state["routing_authorization"]["provider_proofs"]["cloudflare"][
            "model_digest"
        ] = "groq-native"
        self.assertFalse(routing_authorized(state, 42, self.binding, 2, {"choice"}))

    def test_missing_native_proofs_or_changed_live_score_and_progress_block_activation(
        self,
    ):
        api, path = self.prepare_proofs()
        state = load_state(path)
        for j in state["jobs"].values():
            j["model_digest"] = "groq-native"
            j["provider_model_digest"] = "groq-native"
        with self.assertRaisesRegex(
            ValueError, "routing_verified_native_target_day_required"
        ):
            self.authorize(api, state)
        state = load_state(path)
        api.rows[10]["score"] = "0.5"
        with self.assertRaisesRegex(ValueError, "routing_proof_verdict_changed"):
            self.authorize(api, state)
        api.rows[10]["score"] = "1"
        api.progress_delay = True
        with self.assertRaisesRegex(ValueError, "routing_proof_progress_changed"):
            self.authorize(api, state)

    def test_failover_in_same_attempt_causes_one_stepik_answer_post_and_retains_native_digest(
        self,
    ):
        api, path = self.prepare_proofs()
        state = load_state(path)
        marker, _ = self.authorize(api, state)
        state["routing_authorization"] = marker
        save_state(path, state)
        self.now += timedelta(days=1)
        api.server_time = self.now.isoformat()
        api.read_only = False
        before = len(api.sent)
        self.models["cloudflare"].outcomes = iter(
            [self.quota("cloudflare", daily=True)]
        )
        with (
            patch("stepik_solver.application.solving.utcnow", return_value=self.now),
            patch("sys.stdout", new_callable=io.StringIO),
        ):
            run(
                api,
                self.router,
                path,
                target=2,
                dry_run=False,
                expected_user=42,
                check_model=True,
                require_trial=True,
                max_submissions=1,
                task_types={"choice"},
            )
        self.assertEqual(len(api.sent) - before, 1)
        self.assertEqual(api.created[-1], 5)
        job = load_state(path)["jobs"]["5"]
        self.assertEqual(job["model_digest"], self.binding)
        self.assertEqual(job["provider_model_digest"], "groq-native")
        self.assertEqual(job["inference_provider"], "groq")
        self.assertEqual(self.models["cloudflare"].calls, 1)
        self.assertEqual(self.models["groq"].calls, 1)

    def test_both_cooling_preflight_prevents_creating_stepik_attempts(self):
        api = ProofApi()
        for p in ORDER:
            self.store.record("limited", NOW, p, until=NOW + timedelta(hours=1))
        with (
            patch("stepik_solver.application.solving.utcnow", return_value=NOW),
            patch("sys.stdout", new_callable=io.StringIO),
        ):
            with self.assertRaisesRegex(ValueError, "routing_all_providers_limited"):
                run(
                    api,
                    self.router,
                    self.root / "progress.json",
                    dry_run=False,
                    expected_user=42,
                    check_model=True,
                )
        self.assertEqual(api.created, [])
        self.assertEqual(api.sent, [])

    def test_routing_events_coexist_with_daily_notifications_and_deduplicate(self):
        self.models["cloudflare"].outcomes = iter(
            [self.quota("cloudflare", daily=True)]
        )
        self.solve()
        events = read_model_events(self.root, NOW.date(), 42)
        self.assertEqual(len(events), 3)  # initial choice, quota, fallback choice
        self.assertIn("Переключение", events[-1].text)
        self.assertIn(MODELS["groq"], events[-1].text)
        state = {"events": {}}

        class Sender:
            def send(self, chat, text):
                return 1

        sender = Sender()
        events.append(Event(DAY + ":success", "daily"))
        result = dispatch(
            self.root / "delivery.json", state, events, sender, 1, now=NOW
        )
        self.assertEqual(result["sent"], 4)
        self.assertEqual(
            dispatch(self.root / "delivery.json", state, events, sender, 1, now=NOW)[
                "sent"
            ],
            0,
        )
        self.assertEqual({e["status"] for e in state["events"].values()}, {"sent"})
        self.assertIn(
            "Не удалось", read_model_events(self.root, NOW.date(), 99)[0].text
        )

    def test_actual_provider_appears_in_daily_summary_without_raw_private_model_text(
        self,
    ):
        api, path = self.prepare_proofs()
        state = load_state(path)
        marker, _ = self.authorize(api, state)
        state["routing_authorization"] = marker
        save_state(path, state)
        save_state(
            self.root / "reports/daily-latest.json",
            {
                "mode": "daily",
                "account": 42,
                "target": 4,
                "utc_day": DAY,
                "started_at": NOW.isoformat(),
                "finished_at": NOW.isoformat(),
                "stop_reason": "target_reached",
            },
        )
        facts = read_day(self.root, NOW.date(), 4, 42)
        self.assertEqual(len(facts.models), 2)
        self.assertIn("Cloudflare", notification(facts).text)
        self.assertIn("Groq", notification(facts).text)

    def test_factory_builds_private_priority_and_rejects_cross_account(self):
        config = self.root / "cloudflare.json"
        config.write_text(
            json.dumps({"account_id": "0" * 32, "api_token": "SYNTHETIC_" * 8})
        )
        config.chmod(0o600)
        routing = self.root / "routing.json"
        save_state(
            routing,
            {
                "version": 1,
                "account": 42,
                "order": list(ORDER),
                "identities": self.identities,
                "cloudflare_config": str(config),
                "groq_key": str(self.root / "groq.key"),
            },
        )
        values = {
            "LLM_PROVIDER": "priority",
            "LLM_ROUTING_FILE": str(routing),
            "STEPIK_EXPECTED_USER_ID": "42",
            "STATE_DIR": str(self.root),
        }
        self.assertIsInstance(configured_model(values), PriorityModel)
        values["STEPIK_EXPECTED_USER_ID"] = "99"
        with self.assertRaisesRegex(ValueError, "routing_account_mismatch"):
            configured_model(values)
        routing.chmod(0o644)
        with self.assertRaisesRegex(
            ValueError, "private_routing_configuration_invalid"
        ):
            read_routing(routing)

    def test_real_adapter_429_contracts_and_cloudflare_daily_reset(self):
        cf_config = self.root / "cloudflare.json"
        save_state(cf_config, {"account_id": "0" * 32, "api_token": "SYNTHETIC_" * 8})
        key = self.root / "groq.key"
        key.write_text("gsk_" + "OFFLINE_" * 6)
        key.chmod(0o600)
        cf = CloudflareModel(
            config_file=cf_config,
            session=CloudflareTransport(
                [
                    catalog(),
                    Response({"errors": [{"code": 3036, "message": "PRIVATE"}]}, 429),
                ]
            ),
        )
        gq = GroqModel(
            key_file=key,
            busy_seconds=0,
            session=GroqTransport([models(), completion()]),
        )
        self.models = {"cloudflare": cf, "groq": gq}
        self.identities = {p: m.preflight() for p, m in self.models.items()}
        # A new store binds to actual adapter identities, not the fake identities above.
        self.store = RoutingStore(
            self.root, 42, routing_identity(self.identities)["digest"]
        )
        self.router = self.make_router()
        self.router.checked = set(ORDER)
        reply = self.router.solve(
            {"block": {"name": "choice", "text": "Synthetic"}},
            {"dataset": {"options": ["A", "B"], "is_multiple_choice": False}},
        )
        self.assertEqual(reply, {"choices": [True, False]})
        self.assertEqual(
            self.store.read()["cooldowns"]["cloudflare"][:10],
            (NOW + timedelta(days=1)).date().isoformat(),
        )
        self.assertNotIn("PRIVATE", json.dumps(self.store.read()))
