"""Tiny JSON-over-HTTP helper on top of urllib (no third-party deps)."""
from __future__ import annotations

import json
import socket
import urllib.error
import urllib.request

from .types import ProviderError

USER_AGENT = "telegram-assistant/0.1 (+https://github.com/local/telegram-assistant)"


def post_json(url: str, payload: dict, headers: dict, timeout: float) -> tuple[int, dict | str]:
    """POST JSON. Returns (status, parsed_body_or_text). Raises ProviderError on network failure."""
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(url, data=data, method="POST")
    request.add_header("Content-Type", "application/json")
    request.add_header("User-Agent", USER_AGENT)
    for key, value in headers.items():
        request.add_header(key, value)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8", "replace")
            status = response.status
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace") if exc.fp else ""
        return exc.code, _maybe_json(body)
    except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as exc:
        raise ProviderError("network", f"network error: {exc}") from exc
    return status, _maybe_json(body)


def get_text(url: str, headers: dict | None = None, timeout: float = 30) -> tuple[int, str]:
    request = urllib.request.Request(url, method="GET")
    request.add_header("User-Agent", USER_AGENT)
    for key, value in (headers or {}).items():
        request.add_header(key, value)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace") if exc.fp else ""
    except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as exc:
        raise ProviderError("network", f"network error: {exc}") from exc


def _maybe_json(body: str):
    try:
        return json.loads(body)
    except (TypeError, ValueError):
        return body
