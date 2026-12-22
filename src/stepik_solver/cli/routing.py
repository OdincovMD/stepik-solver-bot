"""Check or activate Cloudflare → Groq using real provider-specific proof days."""

import argparse
import json
from pathlib import Path

from stepik_solver.application.routing_authorization import authorize_routing
from stepik_solver.infrastructure.config import (
    DEFAULT_ENV,
    DEFAULT_STATE,
    private_text,
    read_env,
)
from stepik_solver.infrastructure.journal import load_state, state_lock
from stepik_solver.infrastructure.model_routing import DEFAULT_ROUTING
from stepik_solver.infrastructure.plans import read_plan
from stepik_solver.integrations.llm.cloudflare import DEFAULT_CONFIG, CloudflareModel
from stepik_solver.integrations.llm.groq import GroqModel
from stepik_solver.integrations.stepik import Stepik
from stepik_solver.shared.clock import utcnow
from stepik_solver.shared.errors import safe_error


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--check", action="store_true", help="GET model catalogs only; no state writes"
    )
    mode.add_argument(
        "--activate",
        action="store_true",
        help="Verify both native target days, back up, activate",
    )
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV)
    parser.add_argument("--routing-file", type=Path, default=DEFAULT_ROUTING)
    parser.add_argument("--cloudflare-config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument(
        "--groq-key-file", type=Path, default=DEFAULT_ENV.parent / "groq.key"
    )
    args = parser.parse_args()
    try:
        values = read_env(args.env_file)
        account, target = (
            int(values["STEPIK_EXPECTED_USER_ID"]),
            int(values.get("DAILY_TARGET", "25")),
        )
        options = dict(
            max_tokens=int(values.get("LLM_MAX_TOKENS", "4096")),
            proxy_url=values.get("LLM_PROXY_URL"),
        )
        models = {
            "cloudflare": CloudflareModel(
                config_file=args.cloudflare_config, **options
            ),
            "groq": GroqModel(key_file=args.groq_key_file, busy_seconds=0, **options),
        }
        identities = {p: m.preflight() for p, m in models.items()}
        if args.check:
            print(
                json.dumps(
                    {
                        "models_checked": list(models),
                        "generation_requests": 0,
                        "state_changed": False,
                    }
                )
            )
            return 0
        root = Path(values.get("STATE_DIR", DEFAULT_STATE))
        with state_lock(root / "daily-run"), state_lock(root):
            state_path, plan_path = (
                root / "progress.json",
                args.env_file.parent / "daily-plan.json",
            )
            state, plan = load_state(state_path), read_plan(plan_path)
            api = Stepik(values["STEPIK_CLIENT_ID"], values["STEPIK_CLIENT_SECRET"])
            marker, plan = authorize_routing(
                api, state, identities, account, target, set(plan["task_types"]), plan
            )
            state["routing_authorization"] = (
                marker  # preserve native canary, trial and daily authorization
            )
            config = {
                "version": 1,
                "account": account,
                "order": list(models),
                "identities": identities,
                "cloudflare_config": str(args.cloudflare_config.resolve()),
                "groq_key": str(args.groq_key_file.resolve()),
                **options,
            }
            values.update(
                LLM_PROVIDER="priority",
                LLM_MODEL="cloudflare_then_groq",
                LLM_ROUTING_FILE=str(args.routing_file.resolve()),
            )
            for key in ("LLM_BASE_URL", "LLM_API_KEY_FILE"):
                values.pop(key, None)
            updates = {
                args.routing_file: json.dumps(config, indent=2) + "\n",
                state_path: json.dumps(state, indent=2) + "\n",
                plan_path: json.dumps(plan, indent=2) + "\n",
                args.env_file: "".join(k + "=" + v + "\n" for k, v in values.items()),
            }
            backup = (
                root
                / "maintenance"
                / ("routing-" + utcnow().strftime("%Y%m%dT%H%M%S%fZ"))
            )
            if any(path.is_symlink() for path in updates):
                raise ValueError("private_config_symlink_forbidden")
            originals = {
                path: path.read_text() if path.exists() else None for path in updates
            }
            for i, (path, text) in enumerate(originals.items()):
                if text is not None:
                    private_text(
                        backup / (str(i) + "-" + path.name), text, replace=False
                    )
            try:
                for path, text in updates.items():
                    private_text(path, text)
            except BaseException:
                for path, text in originals.items():
                    if text is None:
                        path.unlink(missing_ok=True)
                    else:
                        private_text(path, text)
                raise
            print(
                json.dumps(
                    {
                        "activated": True,
                        "priority": list(models),
                        "target": target,
                        "verified_proofs": {
                            p: len(v["submission_ids"])
                            for p, v in marker["provider_proofs"].items()
                        },
                        "stepik_answer_posts": 0,
                    }
                )
            )
        return 0
    except Exception as exc:
        print("routing_error: " + safe_error(exc))
        return 1
