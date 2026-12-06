import hashlib
import os
import re
import tempfile
from pathlib import Path

from stepik_solver.infrastructure.config import (
    DEFAULT_STATE,
    load_env,
    private_text,
    read_env,
)
from stepik_solver.infrastructure.journal import load_state, save_state, state_lock
from stepik_solver.integrations.llm.groq import BASE, MODEL, GroqModel
from stepik_solver.integrations.stepik import Stepik
from stepik_solver.shared.clock import utcnow


def activate(env_file, key_file, proxy_url):
    """Validate the provider first; preserve all existing Stepik OAuth lines."""
    env_file = Path(env_file)
    load_env(env_file)
    identity = GroqModel(key_file=key_file, proxy_url=proxy_url).preflight()
    current = read_env(env_file)
    updates = {"LLM_PROVIDER": "groq", "LLM_MODEL": MODEL, "LLM_BASE_URL": BASE,
               "LLM_API_KEY_FILE": str(key_file), "LLM_MAX_TOKENS": "4096",
               "DAILY_TARGET": current.get("DAILY_TARGET", "25")}
    if proxy_url:
        updates["LLM_PROXY_URL"] = proxy_url
    if any(not re.fullmatch(r"[^\s'\"`$\\]+", value) for value in updates.values()):
        raise ValueError("unsupported_private_config_value")
    owned = set(updates) | {"LLM_PROXY_URL"}
    rows = [line for line in env_file.read_text().splitlines() if line.partition("=")[0] not in owned]
    rows.extend(key + "=" + value for key, value in updates.items())
    private_text(env_file, "\n".join(rows) + "\n")
    return identity

def install_key(env_file, key_file, key, proxy_url):
    """A rejected replacement must not overwrite a previously working key."""
    load_env(env_file)
    key_file = Path(key_file)
    if key_file.is_symlink():
        raise ValueError("private_config_symlink_forbidden")
    key_file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, name = tempfile.mkstemp(prefix=".groq-check-", dir=key_file.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            stream.write(key + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        GroqModel(key_file=name, proxy_url=proxy_url).preflight()
        private_text(key_file, key + "\n")
        return activate(env_file, key_file, proxy_url)
    finally:
        if os.path.exists(name):
            os.unlink(name)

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
        if path.is_symlink() or path.read_bytes() != old_bytes:
            raise ValueError("oauth_config_changed_during_validation")
        private_text(path, "\n".join(rows) + "\n")
        receipt = {"changed_at": utcnow().isoformat(), **result,
                   "previous_client_fingerprint": hashlib.sha256(values["STEPIK_CLIENT_ID"].encode()).hexdigest()[:16],
                   "new_client_fingerprint": hashlib.sha256(client.encode()).hexdigest()[:16],
                   "old_application_revocation": "owner_action_required"}
        save_state(root / "oauth-rotation.json", receipt)
        return {**result, "configuration_replaced": True, "old_application_revocation": "owner_action_required"}
