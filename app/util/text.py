"""Text helpers: Telegram message splitting and small formatting utilities."""
from __future__ import annotations

TELEGRAM_LIMIT = 4096
SAFE_CHUNK = 3800


def split_message(text: str, limit: int = SAFE_CHUNK) -> list[str]:
    """Split text into chunks that fit a Telegram message.

    Prefers paragraph breaks, then line breaks, then spaces, and only hard-splits
    as a last resort. Never returns an empty list for non-empty input.
    """
    text = (text or "").strip()
    if not text:
        return []
    if len(text) <= limit:
        return [text]

    chunks: list[str] = []
    remaining = text
    while len(remaining) > limit:
        window = remaining[:limit]
        cut = window.rfind("\n\n")
        if cut < limit // 2:
            cut = window.rfind("\n")
        if cut < limit // 2:
            cut = window.rfind(" ")
        if cut <= 0:
            cut = limit
        chunks.append(remaining[:cut].rstrip())
        remaining = remaining[cut:].lstrip()
    if remaining:
        chunks.append(remaining)
    return [c for c in chunks if c]


def truncate(text: str, limit: int = 4000, note: str = "\n…(تم الاختصار)") -> str:
    if text is None:
        return ""
    if len(text) <= limit:
        return text
    return text[: max(0, limit - len(note))] + note


def one_line(text: str, limit: int = 120) -> str:
    flat = " ".join((text or "").split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"
