"""Interactive first setup using the owner's Stepik OAuth and model credentials."""
import argparse
import getpass
import json
import re
import sys
import tempfile
import warnings
from pathlib import Path

from bot import safe_error
from config import DEFAULT_ENV, DEFAULT_STATE, private_text
from groq_solver import BASE, MODEL, GroqModel
from stepik import Stepik


def create_config(env_file, client, secret, expected, *, groq_key=None, provider="groq",
                  proxy_url=None, target=25, state_dir=DEFAULT_STATE, api_factory=Stepik, model_factory=GroqModel):
    path = Path(env_file).expanduser().absolute()
    if path.exists() or path.is_symlink():
        raise ValueError("private_configuration_already_exists")
    if provider not in {"groq", "local"} or not 1 <= target <= 100:
        raise ValueError("invalid_provider_or_daily_target")
    if type(expected) is not int or expected <= 0:
        raise ValueError("invalid_expected_user_id")
    if any(not isinstance(v, str) or not re.fullmatch(r"[^\s'\"`$\\]+", v) for v in (client, secret)):
        raise ValueError("invalid_oauth_value")
    if provider == "local" and proxy_url:
        raise ValueError("local_provider_does_not_use_proxy")
    api = api_factory(client, secret)
    api.read_only = True
    if api.identity() != expected:
        raise ValueError("unexpected_oauth_account")
    # Authentication verifies scopes; setup never creates attempts or sends answers.
    rows = {"STEPIK_CLIENT_ID": client, "STEPIK_CLIENT_SECRET": secret,
            "STEPIK_EXPECTED_USER_ID": str(expected), "LLM_PROVIDER": provider,
            "DAILY_TARGET": str(target), "STATE_DIR": str(Path(state_dir).expanduser().absolute())}
    key_file = path.parent / ("groq.key" if provider == "groq" else "llm.key")
    if provider == "groq":
        if not isinstance(groq_key, str) or not re.fullmatch(r"gsk_[A-Za-z0-9_-]{20,}", groq_key):
            raise ValueError("invalid_groq_key_format")
        if key_file.is_symlink() or key_file.exists():
            raise ValueError("private_key_already_exists")
        rows.update(LLM_MODEL=MODEL, LLM_BASE_URL=BASE, LLM_API_KEY_FILE=str(key_file), LLM_MAX_TOKENS="4096")
        if proxy_url:
            rows["LLM_PROXY_URL"] = proxy_url
    else:
        rows.update(LLM_MODEL="raspberry-llm", LLM_BASE_URL="http://127.0.0.1:18085/v1",
                    LLM_API_KEY_FILE=str(key_file), LLM_MAX_TOKENS="384")
    if any(not re.fullmatch(r"[^\s'\"`$\\]+", value) for value in rows.values()):
        raise ValueError("unsupported_private_config_value")
    if provider == "groq":
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        path.parent.chmod(0o700)
        with tempfile.TemporaryDirectory(prefix=".setup-", dir=path.parent) as tmp:
            staged = Path(tmp) / "groq.key"
            private_text(staged, groq_key + "\n", replace=False)
            model_factory(key_file=staged, proxy_url=proxy_url).preflight()
    if api.identity() != expected:
        raise ValueError("oauth_identity_changed")
    if provider == "groq":
        private_text(key_file, groq_key + "\n", replace=False)
    try:
        private_text(path, "\n".join(k + "=" + v for k, v in rows.items()) + "\n", replace=False)
    except Exception:
        # A concurrent setup may have published its config: keep a referenced key.
        if provider == "groq" and not path.exists():
            key_file.unlink(missing_ok=True)
        raise
    return {"configured": True, "provider": provider, "account_matches": True,
            "daily_target": target, "submissions_sent": 0, "timer_enabled": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV)
    parser.add_argument("--provider", choices=["groq", "local"], default="groq")
    parser.add_argument("--proxy-url", help="Optional explicit http:// or socks5h://127.0.0.1:PORT proxy")
    parser.add_argument("--state-dir", type=Path, default=DEFAULT_STATE)
    parser.add_argument("--daily-target", type=int, default=25)
    args = parser.parse_args()
    try:
        if args.env_file.exists() or args.env_file.is_symlink():
            raise ValueError("private_configuration_already_exists")
        if not sys.stdin.isatty():
            raise ValueError("interactive_terminal_required")
        warnings.simplefilter("error", getpass.GetPassWarning)
        client = getpass.getpass("Your Stepik Client ID (hidden): ").strip()
        secret = getpass.getpass("Your Stepik Client Secret (hidden): ").strip()
        expected = int(input("Your numeric Stepik user ID: ").strip())
        key = getpass.getpass("Your Groq API key (hidden): ").strip() if args.provider == "groq" else None
        result = create_config(args.env_file, client, secret, expected, groq_key=key,
            provider=args.provider, proxy_url=args.proxy_url, target=args.daily_target, state_dir=args.state_dir)
        print(json.dumps(result))
        return 0
    except (Exception, KeyboardInterrupt) as exc:
        print("configuration_error: " + safe_error(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
