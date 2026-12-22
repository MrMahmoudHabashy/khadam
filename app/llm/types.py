"""Shared types for the LLM layer."""
from __future__ import annotations

import json
from dataclasses import dataclass, field


@dataclass
class ToolCall:
    id: str
    name: str
    arguments_raw: str = "{}"
    arguments: dict = field(default_factory=dict)

    def as_message_dict(self) -> dict:
        return {
            "id": self.id,
            "type": "function",
            "function": {"name": self.name, "arguments": self.arguments_raw or "{}"},
        }


@dataclass
class ChatResult:
    text: str
    tool_calls: list[ToolCall]
    provider: str
    model: str
    tools_stripped: bool = False
    usage: dict = field(default_factory=dict)


class ProviderError(Exception):
    """A provider call failed in a way the router can classify."""

    def __init__(self, kind: str, message: str, status: int | None = None, retry_after: float | None = None):
        super().__init__(message)
        self.kind = kind          # auth | rate_limit | server | network | bad_request | tools | empty | unknown
        self.status = status
        self.retry_after = retry_after


def parse_arguments(raw) -> dict:
    """Tool arguments arrive as a JSON string, sometimes already a dict."""
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}
