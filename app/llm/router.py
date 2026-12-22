"""Provider router: key rotation, cooldowns and automatic fallback.

Order of attempts for one request:
  provider[0].key[0] -> provider[0].key[1] -> ... -> provider[1].key[0] -> ...

A slot is one (provider, key) pair. Failures put that slot in a cooldown, so the
next request skips it until the cooldown expires. Cooldowns survive restarts via
a small JSON state file.
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path

from .http import post_json
from .providers import ProviderConfig
from .types import ChatResult, ProviderError, ToolCall, parse_arguments

log = logging.getLogger(__name__)

# Cooldown seconds by error kind.
COOLDOWNS = {
    "auth": 1800,
    "rate_limit": 120,
    "server": 45,
    "network": 30,
    "bad_request": 30,
    "tools": 3600,
    "empty": 10,
    "unknown": 30,
}


@dataclass
class Slot:
    provider: ProviderConfig
    key_index: int
    key: str

    @property
    def id(self) -> str:
        return f"{self.provider.key}#{self.key_index}"

    @property
    def label(self) -> str:
        return f"{self.provider.label}[{self.key_index + 1}]"


@dataclass
class SlotState:
    failures: int = 0
    cooldown_until: float = 0.0
    last_error: str = ""
    last_used: float = 0.0
    success_count: int = 0


class ProviderRouter:
    def __init__(
        self,
        providers: list[ProviderConfig],
        state_path: Path | None = None,
        timeout: int | None = None,
    ):
        self.providers = [p for p in providers if p.configured]
        self.state_path = Path(state_path) if state_path else None
        self.timeout_override = timeout
        self._state: dict[str, SlotState] = {}
        self._no_tools: set[str] = set()
        self._cursors: dict[str, int] = {}
        self._load_state()

    # ---------------------------------------------------------------- public

    @property
    def available(self) -> bool:
        return bool(self.providers)

    def chat(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        temperature: float = 0.3,
        max_tokens: int = 1600,
        allow_tools: bool = True,
    ) -> ChatResult:
        if not self.providers:
            raise ProviderError("auth", "لا يوجد أي مزود مضبوط. ضيف مفتاح واحد على الأقل في .env")

        errors: list[str] = []
        tried: set[str] = set()
        skipped = 0
        for slot in self._slots():
            if slot.id in tried:
                continue
            tried.add(slot.id)
            if self._in_cooldown(slot.id):
                skipped += 1
                continue
            use_tools = bool(tools) and allow_tools and slot.provider.key not in self._no_tools
            try:
                result = self._call(slot, messages, tools if use_tools else None, temperature, max_tokens)
                self._record_success(slot)
                return result
            except ProviderError as exc:
                errors.append(f"{slot.label}: {exc.kind} {exc}")
                if exc.kind == "tools" and use_tools:
                    # Model cannot do native tool calling: remember it and retry without tools.
                    self._no_tools.add(slot.provider.key)
                    try:
                        result = self._call(slot, messages, None, temperature, max_tokens)
                        result.tools_stripped = True
                        self._record_success(slot)
                        return result
                    except ProviderError as retry_exc:
                        errors.append(f"{slot.label}: {retry_exc.kind} {retry_exc}")
                        self._record_failure(slot, retry_exc)
                        continue
                self._record_failure(slot, exc)
                continue

        if skipped and not errors:
            wait = min(
                (int(self._state[s.id].cooldown_until - time.time()) for s in self._slots()
                 if s.id in self._state),
                default=60,
            )
            raise ProviderError(
                "rate_limit",
                f"كل المفاتيح في استبعاد مؤقت. أقرب مفتاح بيرجع بعد {max(wait, 5)} ثانية.",
            )
        raise ProviderError("unknown", "كل المزودين فشلوا: " + " | ".join(errors[-4:]))

    def status(self) -> list[dict]:
        now = time.time()
        rows = []
        for slot in self._slots():
            state = self._state.get(slot.id, SlotState())
            remaining = max(0, int(state.cooldown_until - now))
            rows.append(
                {
                    "slot": slot.id,
                    "label": slot.label,
                    "model": slot.provider.model,
                    "ready": remaining == 0,
                    "cooldown_left": remaining,
                    "failures": state.failures,
                    "ok": state.success_count,
                    "last_error": state.last_error,
                    "tools": slot.provider.key not in self._no_tools,
                }
            )
        return rows

    def mark_no_tools(self, provider_key: str) -> None:
        self._no_tools.add(provider_key)

    def tools_enabled(self, provider_key: str) -> bool:
        return provider_key not in self._no_tools

    # --------------------------------------------------------------- internals

    def _slots(self) -> list[Slot]:
        slots: list[Slot] = []
        for provider in self.providers:
            count = len(provider.keys)
            if count == 0:
                continue
            start = self._cursors.get(provider.key, 0) % count
            for offset in range(count):
                index = (start + offset) % count
                slots.append(Slot(provider, index, provider.keys[index]))
        return slots

    def _in_cooldown(self, slot_id: str) -> bool:
        state = self._state.get(slot_id)
        return bool(state and state.cooldown_until > time.time())

    def _record_success(self, slot: Slot) -> None:
        state = self._state.setdefault(slot.id, SlotState())
        state.failures = 0
        state.cooldown_until = 0.0
        state.last_error = ""
        state.success_count += 1
        state.last_used = time.time()
        # Start the next request at this key, spreading load across keys.
        self._cursors[slot.provider.key] = slot.key_index
        self._save_state()

    def _record_failure(self, slot: Slot, exc: ProviderError) -> None:
        state = self._state.setdefault(slot.id, SlotState())
        state.failures += 1
        state.last_error = f"{exc.kind}: {exc}"
        state.last_used = time.time()
        base = COOLDOWNS.get(exc.kind, COOLDOWNS["unknown"])
        if exc.retry_after:
            base = max(base, int(exc.retry_after))
        # Exponential backoff for repeated failures, capped at an hour.
        delay = min(base * (2 ** min(state.failures - 1, 3)), 3600)
        state.cooldown_until = time.time() + delay
        if exc.kind == "auth":
            self._cursors[slot.provider.key] = (slot.key_index + 1) % max(1, len(slot.provider.keys))
        log.warning("provider %s failed (%s), cooling down %ss", slot.label, exc.kind, int(delay))
        self._save_state()

    def _call(
        self,
        slot: Slot,
        messages: list[dict],
        tools: list[dict] | None,
        temperature: float,
        max_tokens: int,
    ) -> ChatResult:
        provider = slot.provider
        payload: dict = {
            "model": provider.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        headers = {"Authorization": f"Bearer {slot.key}", **provider.extra_headers}
        timeout = self.timeout_override or provider.timeout
        status, body = post_json(provider.chat_url, payload, headers, timeout)

        if status >= 400:
            raise self._classify(status, body)

        if not isinstance(body, dict):
            raise ProviderError("server", f"رد غير متوقع: {str(body)[:200]}", status)

        choices = body.get("choices") or []
        if not choices:
            raise ProviderError("empty", f"رد من غير choices: {json.dumps(body)[:200]}", status)
        message = choices[0].get("message") or {}
        text = _content_to_text(message.get("content"))
        tool_calls = _extract_tool_calls(message)
        if not text and not tool_calls:
            finish = choices[0].get("finish_reason")
            raise ProviderError("empty", f"رد فاضي (finish_reason={finish})", status)
        return ChatResult(
            text=text,
            tool_calls=tool_calls,
            provider=provider.key,
            model=provider.model,
            usage=body.get("usage") or {},
        )

    @staticmethod
    def _classify(status: int, body) -> ProviderError:
        detail = body.get("error") if isinstance(body, dict) else body
        if isinstance(detail, dict):
            detail_text = str(detail.get("message") or detail)
        else:
            detail_text = str(detail or "")
        lowered = detail_text.lower()
        retry_after = None
        if isinstance(body, dict):
            for key in ("retry_after", "retry-after"):
                value = body.get(key)
                if isinstance(value, (int, float)):
                    retry_after = float(value)
        auth_hints = ("api key", "api_key", "invalid key", "unauthenticated", "invalid token", "jwt")
        if status in (401, 403) or (status == 400 and any(h in lowered for h in auth_hints)):
            return ProviderError("auth", detail_text[:300], status)
        if status == 429:
            return ProviderError("rate_limit", detail_text[:300], status, retry_after)
        if status in (400, 422):
            if "tool" in lowered or "function" in lowered:
                return ProviderError("tools", detail_text[:300], status)
            if "context" in lowered or "token" in lowered or "too long" in lowered:
                return ProviderError("bad_request", "السياق طويل: " + detail_text[:250], status)
            return ProviderError("bad_request", detail_text[:300], status)
        if status >= 500:
            return ProviderError("server", detail_text[:300], status)
        return ProviderError("unknown", f"HTTP {status}: {detail_text[:300]}", status)

    # ------------------------------------------------------------ persistence

    def _load_state(self) -> None:
        if not self.state_path or not self.state_path.is_file():
            return
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        for slot_id, data in (raw.get("slots") or {}).items():
            try:
                self._state[slot_id] = SlotState(
                    failures=int(data.get("failures", 0)),
                    cooldown_until=float(data.get("cooldown_until", 0)),
                    last_error=str(data.get("last_error", "")),
                    last_used=float(data.get("last_used", 0)),
                    success_count=int(data.get("success_count", 0)),
                )
            except (TypeError, ValueError):
                continue
        self._no_tools = set(raw.get("no_tools") or [])

    def _save_state(self) -> None:
        if not self.state_path:
            return
        payload = {
            "slots": {
                slot_id: {
                    "failures": s.failures,
                    "cooldown_until": s.cooldown_until,
                    "last_error": s.last_error,
                    "last_used": s.last_used,
                    "success_count": s.success_count,
                }
                for slot_id, s in self._state.items()
            },
            "no_tools": sorted(self._no_tools),
        }
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.state_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self.state_path)
        except OSError as exc:
            log.debug("could not save router state: %s", exc)


def _content_to_text(content) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict):
                if item.get("type") in (None, "text"):
                    parts.append(str(item.get("text") or ""))
            elif isinstance(item, str):
                parts.append(item)
        return "".join(parts).strip()
    return str(content).strip()


def _extract_tool_calls(message: dict) -> list[ToolCall]:
    raw_calls = message.get("tool_calls") or []
    calls: list[ToolCall] = []
    for index, item in enumerate(raw_calls):
        if not isinstance(item, dict):
            continue
        function = item.get("function") or {}
        name = function.get("name") or item.get("name")
        if not name:
            continue
        raw_args = function.get("arguments")
        if isinstance(raw_args, dict):
            arguments = raw_args
            raw_str = json.dumps(raw_args, ensure_ascii=False)
        else:
            raw_str = raw_args or "{}"
            arguments = parse_arguments(raw_str)
        calls.append(
            ToolCall(
                id=str(item.get("id") or f"call_{index}"),
                name=str(name),
                arguments_raw=raw_str,
                arguments=arguments,
            )
        )
    return calls
