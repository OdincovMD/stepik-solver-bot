"""Telegram HTTP adapter. Token-bearing URLs and response bodies are never logged."""
import re
import stat
from pathlib import Path

import requests

from stepik_solver.notifications.ports import DeliveryError


class Telegram:
    def __init__(self, token_file, proxy_url=None, session=None):
        self.path = Path(token_file)
        if proxy_url and not re.fullmatch(r"(?:http|socks5h)://127\.0\.0\.1:[0-9]{1,5}", proxy_url):
            raise DeliveryError("telegram_proxy_must_be_explicit_loopback")
        self.proxy = {"https": proxy_url} if proxy_url else {}
        self.session = session or requests.Session()
        self.session.trust_env = False

    def token(self):
        try:
            if self.path.is_symlink() or stat.S_IMODE(self.path.stat().st_mode) & 0o077:
                raise DeliveryError("telegram_key_must_be_private")
            token = self.path.read_text().strip()
            if not re.fullmatch(r"[1-9][0-9]{5,19}:[A-Za-z0-9_-]{20,128}", token):
                raise DeliveryError("telegram_invalid_token_format")
            return token
        except OSError:
            raise DeliveryError("telegram_private_key_required") from None

    def call(self, method, payload=None):
        if method not in {"getMe", "getWebhookInfo", "getUpdates", "getChat", "sendMessage"}:
            raise DeliveryError("telegram_method_not_allowed")
        url = "https://api.telegram.org/bot" + self.token() + "/" + method
        try:
            response = self.session.post(url, json=payload or {}, proxies=self.proxy,
                timeout=(10, 25), allow_redirects=False)
        except requests.RequestException:
            raise DeliveryError("telegram_transport_failed") from None
        try:
            if response.status_code == 429:
                try:
                    delay = response.json().get("parameters", {}).get("retry_after", 300)
                    delay = min(86400, max(1, delay)) if type(delay) is int else 300
                except (ValueError, AttributeError):
                    delay = 300
                raise DeliveryError("telegram_http_429", retry_after=delay)
            if response.status_code != 200:
                raise DeliveryError("telegram_http_" + str(response.status_code))
            data = response.json()
            if not isinstance(data, dict) or data.get("ok") is not True:
                raise DeliveryError("telegram_invalid_response")
            return data["result"]
        except (ValueError, KeyError) as exc:
            if isinstance(exc, DeliveryError):
                raise
            raise DeliveryError("telegram_invalid_response") from None
        finally:
            response.close()

    def send(self, chat_id, text):
        result = self.call("sendMessage", {"chat_id": chat_id, "text": text,
            "protect_content": True, "link_preview_options": {"is_disabled": True}})
        if (not isinstance(result, dict) or type(result.get("message_id")) is not int
                or not isinstance(result.get("chat"), dict)
                or result.get("chat", {}).get("id") != chat_id):
            raise DeliveryError("telegram_delivery_not_confirmed")
        return result["message_id"]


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
