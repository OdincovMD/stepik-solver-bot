"""Replace OAuth in an interactive Pi terminal, after GET-only identity checks."""
import argparse
import getpass
import json
import sys
import warnings
from pathlib import Path

from stepik_solver.application.credentials import check_credentials, rotate
from stepik_solver.infrastructure.config import DEFAULT_ENV, read_env
from stepik_solver.shared.errors import safe_error


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV)
    parser.add_argument("--check-current", action="store_true", help="GET-only check, no replacement")
    args = parser.parse_args()
    try:
        if args.check_current:
            values = read_env(args.env_file)
            result = check_credentials(values, values["STEPIK_CLIENT_ID"], values["STEPIK_CLIENT_SECRET"])
        else:
            if not sys.stdin.isatty():
                raise ValueError("interactive_pi_terminal_required")
            warnings.simplefilter("error", getpass.GetPassWarning)
            client = getpass.getpass("NEW Stepik Client ID (hidden): ").strip()
            secret = getpass.getpass("NEW Stepik Client Secret (hidden): ").strip()
            result = rotate(args.env_file, client, secret)
        print(json.dumps(result))
        return 0
    except (Exception, KeyboardInterrupt) as exc:
        print("oauth_rotation_error: " + safe_error(exc), file=sys.stderr)
        return 1
