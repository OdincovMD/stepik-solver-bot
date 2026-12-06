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
  echo 'Usage: scripts/install-dashboard.sh [--enable]' >&2
  exit 1
fi
cd "$task_root"
task_tmp="$(mktemp -d)"
trap 'rm -rf "$task_tmp"' EXIT
.venv/bin/python - "$task_root" "$task_user" "$task_tmp" <<'PY'
import sys
from pathlib import Path
root, user, output = sys.argv[1:]
home = str(Path.home())
if any(c in root + home for c in '\n\r"\\%'):
    raise SystemExit('Unsupported characters in project path')
for name in ['stepik-dashboard.service', 'stepik-dashboard.timer']:
    text = (Path(root) / 'deploy/systemd' / name).read_text()
    for key, value in {'@PROJECT_DIR@': root, '@USER@': user, '@HOME_DIR@': home}.items():
        text = text.replace(key, value)
    (Path(output) / name).write_text(text)
PY
systemd-analyze verify "$task_tmp/stepik-dashboard.service" "$task_tmp/stepik-dashboard.timer"
sudo install -m 644 "$task_tmp"/*.service "$task_tmp"/*.timer /etc/systemd/system/
sudo systemctl daemon-reload
if [[ "$task_enable" == --enable ]]; then
  sudo systemctl start stepik-dashboard.service
  sudo systemctl enable --now stepik-dashboard.timer
else
  echo 'Installed public read-only status units. Existing enable/disable state was preserved.'
fi
systemctl list-timers --all stepik-dashboard.timer --no-pager
