"""Pair an owner's new Telegram bot and private chat through hidden local input."""
import argparse
import getpass
import json
import re
import secrets
import sys
import tempfile
import warnings
from datetime import datetime, timezone
from pathlib import Path

from config import DEFAULT_ENV, private_text, read_env
from notifications.configuration import DEFAULT_SETTINGS
from notifications.telegram import Telegram


def paired_chat(updates, code):
    if not isinstance(updates, list):
        raise ValueError("telegram_updates_invalid")
    ids = set()
    for update in updates:
        message = update.get("message", {}) if isinstance(update, dict) else {}
        if not isinstance(message, dict):
            continue
        chat, owner = message.get("chat", {}), message.get("from", {})
        if not isinstance(chat, dict) or not isinstance(owner, dict):
            continue
        if (message.get("text") == "/start " + code and chat.get("type") == "private"
                and type(chat.get("id")) is int and chat["id"] > 0
                and owner.get("id") == chat["id"] and not owner.get("is_bot", False)):
            ids.add(chat["id"])
    if len(ids) != 1:
        raise ValueError("telegram_pairing_message_required")
    return ids.pop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", type=Path, default=DEFAULT_SETTINGS)
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV)
    parser.add_argument("--proxy-url", help="Optional explicit loopback HTTP or SOCKS5h proxy")
    parser.add_argument("--use-llm-proxy", action="store_true", help="Reuse the existing explicit model proxy")
    parser.add_argument("--deadline-utc", default="18:00", help="Daily watchdog deadline, HH:MM UTC")
    args = parser.parse_args()
    try:
        if args.settings.exists() or args.settings.is_symlink():
            raise ValueError("telegram_settings_already_exist")
        if not sys.stdin.isatty():
            raise ValueError("interactive_terminal_required")
        if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", args.deadline_utc):
            raise ValueError("telegram_invalid_deadline")
        values = read_env(args.env_file)
        proxy = args.proxy_url
        if args.use_llm_proxy:
            if proxy is not None or not values.get("LLM_PROXY_URL"):
                raise ValueError("telegram_existing_proxy_required")
            proxy = values["LLM_PROXY_URL"]
        key_path = args.settings.parent.absolute() / "telegram.key"
        if key_path.exists() or key_path.is_symlink():
            raise ValueError("telegram_private_key_already_exists")
        warnings.simplefilter("error", getpass.GetPassWarning)
        token = getpass.getpass("Telegram bot token (hidden): ").strip()
        args.settings.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.TemporaryDirectory(prefix=".telegram-setup-", dir=args.settings.parent) as tmp:
            staged = Path(tmp) / "token.key"
            private_text(staged, token + "\n", replace=False)
            api = Telegram(staged, proxy)
            bot = api.call("getMe")
            if not isinstance(bot, dict) or type(bot.get("id")) is not int or not bot.get("is_bot") or not re.fullmatch(r"[A-Za-z0-9_]+", bot.get("username", "")):
                raise ValueError("telegram_bot_identity_invalid")
            webhook = api.call("getWebhookInfo")
            if not isinstance(webhook, dict) or webhook.get("url"):
                raise ValueError("telegram_existing_webhook_not_supported")
            code = secrets.token_urlsafe(12)
            print("Open https://t.me/" + bot["username"] + " and send: /start " + code)
            input("After sending the pairing command in your PRIVATE chat, press Enter: ")
            updates = api.call("getUpdates", {"timeout": 0, "allowed_updates": ["message"]})
            chat_id = paired_chat(updates, code)
        settings = {"version": 1, "bot_id": bot["id"], "chat_id": chat_id, "token_file": str(key_path),
                    "proxy_url": proxy, "enabled_from": datetime.now(timezone.utc).date().isoformat(),
                    "deadline_utc": args.deadline_utc}
        private_text(key_path, token + "\n", replace=False)
        try:
            private_text(args.settings, json.dumps(settings, indent=2) + "\n", replace=False)
        except Exception:
            if not args.settings.exists():
                key_path.unlink(missing_ok=True)
            raise
        print(json.dumps({"telegram_configured": True, "test_message_sent": False, "timers_enabled": False}))
        return 0
    except (Exception, KeyboardInterrupt) as exc:
        code = str(exc)
        reason = code if isinstance(exc, ValueError) and re.fullmatch(r"[a-z_0-9]+", code) else type(exc).__name__
        print("telegram_configuration_error: " + reason)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
