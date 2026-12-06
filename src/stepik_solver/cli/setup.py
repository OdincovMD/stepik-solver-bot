"""Interactive first setup using the owner's Stepik OAuth and model credentials."""
import argparse
import getpass
import json
import sys
import warnings
from pathlib import Path

from stepik_solver.application.setup import create_config
from stepik_solver.infrastructure.config import DEFAULT_ENV, DEFAULT_STATE
from stepik_solver.shared.errors import safe_error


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
