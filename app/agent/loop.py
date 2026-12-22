"""The agent loop: model call -> tool calls -> model call -> final answer."""
from __future__ import annotations

import json
import logging
import re
from typing import Callable

from ..llm.router import ProviderRouter
from ..llm.types import ChatResult, ProviderError, ToolCall, parse_arguments
from ..tools.base import ToolContext, ToolRegistry
from .prompts import build_system_prompt, text_tool_instruction

log = logging.getLogger(__name__)

MAX_TOOL_OUTPUT = 8000
FALLBACK_TEXT = "حصلت مشكلة وأنا بجهز الرد. جرب تاني بعد لحظة."


class Agent:
    def __init__(self, router: ProviderRouter, tools: ToolRegistry, store, config, logger=None):
        self.router = router
        self.tools = tools
        self.store = store
        self.config = config
        self.log = logger or log

    # ------------------------------------------------------------------ public

    def handle(self, chat_id: int, user_text: str, notify: Callable[[str], None] | None = None) -> str:
        """Run one user turn and return the reply text."""
        user_text = (user_text or "").strip()
        if not user_text:
            return "ابعتلي رسالة نصية وأنا أرد."

        notes = self.store.list_notes(chat_id) if self.store else []
        system_prompt = build_system_prompt(
            getattr(self.config, "system_prompt", ""),
            self.tools.describe(),
            getattr(self.config, "timezone", "Africa/Cairo"),
            notes,
        )
        history = self.store.history(
            chat_id,
            limit=getattr(self.config, "history_messages", 16),
            max_chars=getattr(self.config, "history_max_chars", 12000),
        ) if self.store else []
        messages: list[dict] = [{"role": "system", "content": system_prompt}]
        messages.extend(history)
        messages.append({"role": "user", "content": user_text})

        if self.store:
            self.store.add_message(chat_id, "user", user_text)

        ctx = ToolContext(
            chat_id=chat_id,
            memory=self.store,
            config=self.config,
            files_dir=getattr(self.config, "files_dir", None),
        )
        reply = self._run_loop(messages, ctx, notify)

        if self.store:
            self.store.add_message(chat_id, "assistant", reply)
        return reply

    # ----------------------------------------------------------------- internals

    def _run_loop(self, messages: list[dict], ctx: ToolContext, notify) -> str:
        schemas = self.tools.schemas()
        text_mode = False
        last_text = ""
        max_steps = max(1, getattr(self.config, "max_steps", 6))

        for step in range(max_steps):
            try:
                result: ChatResult = self.router.chat(
                    messages,
                    tools=None if text_mode else schemas,
                )
            except ProviderError as exc:
                self.log.error("provider failure: %s", exc)
                return _provider_failure_text(exc)

            if result.text:
                last_text = result.text

            if result.tools_stripped and not text_mode:
                text_mode = True
                messages.append({"role": "assistant", "content": result.text or ""})
                messages.append({"role": "user", "content": text_tool_instruction(self.tools.describe())})
                continue

            calls = result.tool_calls
            if not calls and text_mode and result.text:
                parsed = parse_text_tool_call(result.text)
                if parsed:
                    calls = [parsed]

            if not calls:
                return result.text.strip() or last_text.strip() or FALLBACK_TEXT

            if text_mode:
                messages.append({"role": "assistant", "content": result.text or ""})
            else:
                messages.append(
                    {
                        "role": "assistant",
                        "content": result.text or "",
                        "tool_calls": [call.as_message_dict() for call in calls],
                    }
                )
            for call in calls:
                if notify:
                    notify(call.name)
                output = self.tools.call(call.name, call.arguments, ctx)
                self.log.info("tool %s -> %s", call.name, output[:160].replace("\n", " "))
                if text_mode:
                    messages.append({"role": "user", "content": f"نتيجة الأداة {call.name}:\n{_clip(output)}"})
                else:
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call.id,
                            "name": call.name,
                            "content": _clip(output),
                        }
                    )

        if last_text.strip():
            return last_text.strip()
        return "مش قادر أكمل الخطوات دي. جرب تبسط الطلب شوية."


def _clip(text: str, limit: int = MAX_TOOL_OUTPUT) -> str:
    text = "" if text is None else str(text)
    if len(text) <= limit:
        return text
    return text[:limit] + "\n…(تم اختصار النتيجة)"


def _provider_failure_text(exc: ProviderError) -> str:
    if exc.kind == "auth":
        return "مفاتيح المزودين مرفوضة. راجع المفاتيح في .env."
    if exc.kind == "rate_limit":
        return "كل المزودين وصلوا حد الاستخدام دلوقتي. جرب تاني بعد دقايق."
    if exc.kind == "network":
        return "مش قادر أوصل لمزود الموديل. اتأكد من النت وجرب تاني."
    return "الموديل مش راضي يرد دلوقتي. جرب تاني بعد لحظة."


FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.S)


def parse_text_tool_call(text: str) -> ToolCall | None:
    """Pull a {"tool": ..., "args": {...}} object out of a plain-text reply."""
    if not text or "tool" not in text:
        return None
    candidates = [m.group(1) for m in FENCE_RE.finditer(text)]
    if not candidates:
        start = text.find("{")
        while start != -1:
            depth = 0
            for index in range(start, len(text)):
                char = text[index]
                if char == "{":
                    depth += 1
                elif char == "}":
                    depth -= 1
                    if depth == 0:
                        candidates.append(text[start : index + 1])
                        break
            break
    for candidate in candidates:
        try:
            data = json.loads(candidate)
        except ValueError:
            continue
        if not isinstance(data, dict):
            continue
        name = data.get("tool") or data.get("name")
        if not name:
            continue
        args = data.get("args") or data.get("arguments") or {}
        return ToolCall(
            id="text_call",
            name=str(name),
            arguments_raw=json.dumps(args, ensure_ascii=False),
            arguments=parse_arguments(args),
        )
    return None
