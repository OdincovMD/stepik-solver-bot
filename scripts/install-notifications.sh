#!/usr/bin/env bash
set -euo pipefail
task_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
task_user="$(id -un)"
if [[ "$EUID" == 0 ]]; then
  echo 'Run as the normal bot user; sudo is used only to install units.' >&2
  exit 1
fi
task_enable="${1:-}"
if [[ -n "$task_enable" && "$task_enable" != --enable ]]; then
  echo 'Usage: scripts/install-notifications.sh [--enable]' >&2
  exit 1
fi
cd "$task_root"
if [[ "$task_enable" == --enable ]]; then
  .venv/bin/python -m stepik_solver notify --check
  .venv/bin/python - <<'PY'
import json
from pathlib import Path
from stepik_solver.infrastructure.config import DEFAULT_ENV, DEFAULT_STATE, read_env
from stepik_solver.notifications.configuration import DEFAULT_SETTINGS, load_settings
settings = load_settings()
values = read_env(DEFAULT_ENV)
root = Path(values.get('STATE_DIR', str(DEFAULT_STATE)))
p = root / 'notifications/test-delivery.json'
proof = json.loads(p.read_text()) if p.exists() else {}
if (proof.get('chat_id') != settings['chat_id'] or proof.get('bot_id') != settings['bot_id']
        or not proof.get('message_id')):
    raise SystemExit('Run stepik-solver notify --test and verify receipt in your chat first.')
PY
fi
task_tmp="$(mktemp -d)"
trap 'rm -rf "$task_tmp"' EXIT
.venv/bin/python - "$task_root" "$task_user" "$task_tmp" <<'PY'
import sys
from pathlib import Path
from stepik_solver.notifications.configuration import DEFAULT_SETTINGS, load_settings
root, user, output = sys.argv[1:]
home = str(Path.home())
if any(c in root + home for c in '\n\r"\\%'):
    raise SystemExit('Unsupported characters in project path')
deadline = load_settings()['deadline_utc'] if DEFAULT_SETTINGS.exists() else '18:00'
for name in ['stepik-notify.service', 'stepik-notify.timer', 'stepik-watchdog.service', 'stepik-watchdog.timer']:
    text = (Path(root) / 'deploy/systemd' / name).read_text()
    for key, value in {'@PROJECT_DIR@': root, '@USER@': user, '@HOME_DIR@': home, '@DEADLINE_UTC@': deadline}.items():
        text = text.replace(key, value)
    (Path(output) / name).write_text(text)
PY
systemd-analyze verify "$task_tmp"/*.service "$task_tmp"/*.timer
sudo install -m 644 "$task_tmp"/*.service "$task_tmp"/*.timer /etc/systemd/system/
sudo systemctl daemon-reload
if [[ "$task_enable" == --enable ]]; then
  sudo systemctl enable --now stepik-notify.timer stepik-watchdog.timer
else
  echo 'Installed notification units. Existing enable/disable state was preserved.'
fi
systemctl list-timers --all stepik-notify.timer stepik-watchdog.timer --no-pager
