"""Configure Groq on Pi in your own terminal. Never pass a key in argv or chat."""
import argparse
import getpass
import json
import re
import sys
import warnings
from pathlib import Path

from stepik_solver.application.credentials import activate, install_key
from stepik_solver.infrastructure.config import DEFAULT_ENV, read_env
from stepik_solver.integrations.llm.groq import GroqModel


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV)
    parser.add_argument("--key-file", type=Path)
    parser.add_argument("--proxy-url", help="Optional explicit loopback proxy; empty string selects direct access")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--use-existing-key", action="store_true", help="Validate and activate a key already saved privately")
    modes.add_argument("--check-only", action="store_true", help="GET-only authentication check; no config or Stepik changes")
    args = parser.parse_args()
    try:
        values = read_env(args.env_file)
        key_file = args.key_file or (Path(values["LLM_API_KEY_FILE"]) if values.get("LLM_PROVIDER") == "groq" and values.get("LLM_API_KEY_FILE") else args.env_file.parent / "groq.key")
        proxy_url = (args.proxy_url if args.proxy_url is not None else values.get("LLM_PROXY_URL")) or None
        if args.check_only:
            identity = GroqModel(key_file=key_file, proxy_url=proxy_url).preflight()
        else:
            if not args.use_existing_key:
                if not sys.stdin.isatty():
                    raise ValueError("interactive_pi_terminal_required")
                warnings.simplefilter("error", getpass.GetPassWarning)
                key = getpass.getpass("Groq API key (hidden): ").strip()
                if not re.fullmatch(r"gsk_[A-Za-z0-9_-]{20,}", key):
                    raise ValueError("invalid_groq_key_format")
                identity = install_key(args.env_file, key_file, key, proxy_url)
            else:
                identity = activate(args.env_file, key_file, proxy_url)
        print(json.dumps({"provider": identity["provider"], "model": identity["name"],
                          "authenticated": True, "activated": not args.check_only,
                          "daily_target": int(values.get("DAILY_TARGET", "25"))}))
        return 0
    except Exception as exc:
        # Never echo third-party exception strings or HTTP bodies.
        reason = str(exc) if isinstance(exc, ValueError) and re.fullmatch(r"[a-z_0-9]+", str(exc)) else type(exc).__name__
        print("groq_configuration_error: " + reason, file=sys.stderr)
        return 1
