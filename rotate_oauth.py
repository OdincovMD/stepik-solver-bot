"""Replace OAuth in an interactive Pi terminal, after GET-only identity checks."""
import argparse
import getpass
import hashlib
import json
import os
import re
import sys
import tempfile
import warnings
from pathlib import Path

from bot import safe_error, utcnow
from config import DEFAULT_ENV, DEFAULT_STATE, read_env
from stepik import Stepik
from storage import load_state, save_state, state_lock


def check_credentials(values, client, secret, factory=Stepik):
    expected = int(values["STEPIK_EXPECTED_USER_ID"])
    api = factory(client, secret)
    api.read_only = True
    if api.identity() != expected:
        raise ValueError("unexpected_oauth_account")
    courses = api.courses()
    if api.identity() != expected:
        raise ValueError("oauth_identity_changed")
    return {"account_matches": True, "courses": len(courses), "scope_read_write": True}


def rotate(env_file, client, secret, factory=Stepik):
    path = Path(env_file)
    values = read_env(path)
    if not values:
        raise ValueError("existing_private_config_required")
    root = Path(values.get("STATE_DIR", str(DEFAULT_STATE)))
    with state_lock(root / "daily-run"), state_lock(root):
        # Do not switch credentials underneath a writer or an unresolved POST.
        old_bytes = path.read_bytes()
        values = read_env(path)
        if any(not re.fullmatch(r"[^\s'\"`$\\]+", val) for val in (client, secret)):
            raise ValueError("invalid_oauth_value")
        if client == values["STEPIK_CLIENT_ID"] or secret == values["STEPIK_CLIENT_SECRET"]:
            raise ValueError("new_oauth_application_required")
        state = load_state(root / "progress.json")
        expected = int(values["STEPIK_EXPECTED_USER_ID"])
        if state.get("account") not in (None, expected):
            raise ValueError("state_belongs_to_another_account")
        if any(j.get("phase") == "sending" for j in state["jobs"].values()):
            raise ValueError("reconcile_pending_before_oauth_rotation")
        result = check_credentials(values, client, secret, factory)
        updates = {"STEPIK_CLIENT_ID": client, "STEPIK_CLIENT_SECRET": secret}
        rows = [line for line in old_bytes.decode().splitlines() if line.partition("=")[0] not in updates]
        rows.extend(key + "=" + value for key, value in updates.items())
        fd, name = tempfile.mkstemp(dir=path.parent, prefix=".oauth-rotation-")
        try:
            with os.fdopen(fd, "w") as out:
                out.write("\n".join(rows) + "\n"); out.flush(); os.fsync(out.fileno())
            if path.is_symlink() or path.read_bytes() != old_bytes:
                raise ValueError("oauth_config_changed_during_validation")
            os.replace(name, path)
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            if os.path.exists(name):
                os.unlink(name)
        receipt = {"changed_at": utcnow().isoformat(), **result,
                   "previous_client_fingerprint": hashlib.sha256(values["STEPIK_CLIENT_ID"].encode()).hexdigest()[:16],
                   "new_client_fingerprint": hashlib.sha256(client.encode()).hexdigest()[:16],
                   "old_application_revocation": "owner_action_required"}
        save_state(root / "oauth-rotation.json", receipt)
        return {**result, "configuration_replaced": True, "old_application_revocation": "owner_action_required"}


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


if __name__ == "__main__":
    raise SystemExit(main())
