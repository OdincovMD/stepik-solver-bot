"""Composition entry point for optional Telegram reports; never starts the solver."""
import argparse
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from config import DEFAULT_ENV, DEFAULT_STATE, read_env
from storage import save_state
from notifications.application import run
from notifications.configuration import DEFAULT_SETTINGS, load_settings
from notifications.telegram import Telegram
from notifications.source import writer_active


def running():
    try:
        result = subprocess.run(["systemctl", "show", "stepik-daily-bot.service", "-p", "ActiveState", "--value"],
            timeout=5, capture_output=True, text=True)
        return result.stdout.strip() in {"active", "activating", "deactivating", "reloading"}
    except (OSError, subprocess.TimeoutExpired):
        return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV)
    parser.add_argument("--settings", type=Path, default=DEFAULT_SETTINGS)
    modes = parser.add_mutually_exclusive_group(required=True)
    for mode in ["poll", "watchdog", "test", "check"]:
        modes.add_argument("--" + mode, action="store_true")
    args = parser.parse_args()
    try:
        settings = load_settings(args.settings)
        sender = Telegram(settings["token_file"], settings.get("proxy_url"))
        values = read_env(args.env_file)
        root = Path(values.get("STATE_DIR", str(DEFAULT_STATE)))
        if args.check or args.test:
            bot = sender.call("getMe")
            chat = sender.call("getChat", {"chat_id": settings["chat_id"]})
            if (not isinstance(bot, dict) or bot.get("id") != settings["bot_id"]
                    or not isinstance(chat, dict) or chat.get("id") != settings["chat_id"] or chat.get("type") != "private"):
                raise ValueError("telegram_configured_identity_mismatch")
            if args.test:
                mid = sender.send(settings["chat_id"], "✅ Stepik Solver Bot: тест оповещений. Решения задач этим действием не отправляются.")
                save_state(root / "notifications/test-delivery.json", {"bot_id": settings["bot_id"],
                    "chat_id": settings["chat_id"], "message_id": mid, "sent_at": datetime.now(timezone.utc).isoformat()})
            print(json.dumps({"telegram_connected": True, "test_message_sent": args.test}))
            return 0
        result = run(settings, root, int(values["STEPIK_EXPECTED_USER_ID"]), int(values.get("DAILY_TARGET", "25")),
                     sender, running=running() or writer_active(root), watchdog=args.watchdog)
        print(json.dumps({"mode": "watchdog" if args.watchdog else "poll", **result}))
        return 3 if result["pending"] else 0
    except Exception as exc:
        code = str(exc)
        reason = code if isinstance(exc, ValueError) and re.fullmatch(r"[a-z_0-9]+", code) else type(exc).__name__
        print("notification_error: " + reason)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
