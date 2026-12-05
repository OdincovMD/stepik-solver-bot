"""Private Telegram settings, separate from model/Stepik credentials."""
import json
import re
import stat
from datetime import date
from pathlib import Path

DEFAULT_SETTINGS = Path.home() / ".config/stepik-daily-bot/telegram.json"


def load_settings(path=DEFAULT_SETTINGS):
    path = Path(path)
    if path.is_symlink() or stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise ValueError("telegram_settings_must_be_private")
    try:
        settings = json.loads(path.read_text())
        if (settings.get("version") != 1 or type(settings.get("chat_id")) is not int or settings["chat_id"] <= 0
                or type(settings.get("bot_id")) is not int or settings["bot_id"] <= 0
                or not Path(settings["token_file"]).is_absolute()
                or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", settings["deadline_utc"])):
            raise ValueError()
        date.fromisoformat(settings["enabled_from"])
        return settings
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ValueError("telegram_settings_invalid") from None
