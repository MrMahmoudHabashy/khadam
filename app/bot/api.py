"""Minimal Telegram Bot API client over long polling (stdlib only)."""
from __future__ import annotations

import json
import logging
import socket
import urllib.error
import urllib.request

from ..util.text import split_message

log = logging.getLogger(__name__)


class TelegramError(Exception):
    def __init__(self, message: str, status: int | None = None, retry_after: float | None = None):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


class TelegramAPI:
    def __init__(self, token: str, base_url: str = "https://api.telegram.org", timeout: int = 30):
        self.token = token
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    # ------------------------------------------------------------- transport

    def _url(self, method: str) -> str:
        return f"{self.base_url}/bot{self.token}/{method}"

    def _call(self, method: str, payload: dict | None = None, timeout: int | None = None) -> dict:
        data = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(self._url(method), data=data, method="POST")
        request.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(request, timeout=timeout or self.timeout) as response:
                body = json.loads(response.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", "replace") if exc.fp else ""
            retry_after = None
            description = raw
            try:
                parsed = json.loads(raw)
                description = parsed.get("description") or raw
                retry_after = (parsed.get("parameters") or {}).get("retry_after")
            except ValueError:
                pass
            raise TelegramError(f"{method}: {description}", exc.code, retry_after) from exc
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as exc:
            raise TelegramError(f"{method}: network error: {exc}") from exc
        if not body.get("ok"):
            raise TelegramError(f"{method}: {body.get('description') or body}")
        return body.get("result")

    # ---------------------------------------------------------------- methods

    def get_me(self) -> dict:
        return self._call("getMe", {}, timeout=20)

    def delete_webhook(self) -> bool:
        try:
            return bool(self._call("deleteWebhook", {"drop_pending_updates": False}, timeout=20))
        except TelegramError as exc:
            log.warning("deleteWebhook failed: %s", exc)
            return False

    def get_updates(self, offset: int | None = None, timeout: int = 25, limit: int = 20) -> list[dict]:
        payload: dict = {"timeout": timeout, "limit": limit, "allowed_updates": ["message"]}
        if offset is not None:
            payload["offset"] = offset
        return self._call("getUpdates", payload, timeout=timeout + 20) or []

    def send_message(self, chat_id: int, text: str, reply_to: int | None = None) -> list[dict]:
        sent: list[dict] = []
        for chunk in split_message(text):
            payload = {
                "chat_id": chat_id,
                "text": chunk,
                "disable_web_page_preview": True,
            }
            if reply_to and not sent:
                payload["reply_to_message_id"] = reply_to
            sent.append(self._call("sendMessage", payload))
        return sent

    def send_typing(self, chat_id: int) -> None:
        try:
            self._call("sendChatAction", {"chat_id": chat_id, "action": "typing"}, timeout=15)
        except TelegramError as exc:
            log.debug("sendChatAction failed: %s", exc)
